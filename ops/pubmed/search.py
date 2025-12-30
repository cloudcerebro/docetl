"""PubMed search via E-utilities (esearch.fcgi).

This module searches PubMed and returns PMIDs for given queries.
It does NOT fetch article details - that's a separate step.
"""

import time
import xml.etree.ElementTree as ET
from typing import Any

import requests

from ops.common.cache import get_cache
from ops.common.logging import get_logger
from ops.common.rate_limiter import create_ncbi_rate_limiter

logger = get_logger(__name__)

# PubMed E-utilities base URL
ESEARCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"

# Rate limiting: NCBI allows 3 requests/second without API key, 10 with key.
# We use 0.34s delay (conservative) to stay under 3/sec limit.
DEFAULT_DELAY_SECONDS = 0.34

# Retry configuration for transient failures (network issues, 500 errors)
MAX_RETRIES = 3
RETRY_BACKOFF_SECONDS = 2.0


def transform(
    queries: list[dict[str, Any]],
    *,
    api_key: str | None = None,
    delay_seconds: float = DEFAULT_DELAY_SECONDS,
    use_cache: bool = True,
) -> list[dict[str, Any]]:
    """
    Search PubMed for each query and return PMIDs.

    Args:
        queries: List of query objects from query_builder, each containing:
            - topic: str
            - query: str (PubMed query string)
            - max_results: int (optional, defaults to 100)
        api_key: Optional NCBI API key for higher rate limits.
        delay_seconds: Delay between requests to respect rate limits.
        use_cache: Whether to use caching for search results (default True).

    Returns:
        List of result objects, each containing:
            - topic: str
            - query: str
            - pmids: list[str]
            - total_count: int (total matches in PubMed, may exceed len(pmids))
            - cached: bool (whether result came from cache)
    """
    logger.info("Searching PubMed for %d queries", len(queries))
    results = []

    # Create rate limiter
    rate_limiter = create_ncbi_rate_limiter(has_api_key=bool(api_key))

    # Get cache instance
    cache = get_cache(enabled=use_cache)
    cache_hits = 0

    for i, query_obj in enumerate(queries):
        topic = query_obj.get("topic", "unknown")
        query = query_obj.get("query", "")
        max_results = query_obj.get("max_results", 100)

        # Check cache first
        if use_cache:
            cached_pmids = cache.get_search(query, max_results)
            if cached_pmids is not None:
                cache_hits += 1
                result = {
                    "topic": topic,
                    "query": query,
                    "pmids": cached_pmids,
                    "total_count": len(cached_pmids),
                    "cached": True,
                }
                results.append(result)
                logger.info(
                    "Topic '%s': loaded %d PMIDs from cache",
                    topic,
                    len(cached_pmids),
                )
                continue

        # Rate limiting using pyrate-limiter (only for non-cached requests)
        if i > 0 and i > cache_hits:
            rate_limiter.acquire()

        logger.debug("Searching topic: %s", topic)
        result = _search_single_query(query_obj, api_key=api_key)
        result["cached"] = False

        # Cache the result
        if use_cache and "error" not in result:
            cache.set_search(
                query,
                result.get("pmids", []),
                max_results=max_results,
                total_count=result.get("total_count"),
            )

        results.append(result)

        # Log progress
        pmid_count = len(result.get("pmids", []))
        total = result.get("total_count", 0)
        logger.info(
            "Topic '%s': found %d/%d PMIDs",
            topic,
            pmid_count,
            total,
        )

    total_pmids = sum(len(r.get("pmids", [])) for r in results)
    logger.info(
        "Search complete: %d total PMIDs across %d topics (%d from cache)",
        total_pmids,
        len(results),
        cache_hits,
    )

    return results


def _search_single_query(
    query_obj: dict[str, Any],
    *,
    api_key: str | None = None,
) -> dict[str, Any]:
    """
    Execute a single PubMed search with retry logic.

    Returns a result dict even on failure (with empty pmids and error info).
    """
    topic = query_obj.get("topic", "")
    query = query_obj.get("query", "")
    max_results = query_obj.get("max_results", 100)

    # Build request parameters
    params = {
        "db": "pubmed",
        "term": query,
        "retmax": max_results,
        "retmode": "xml",
        "usehistory": "n",  # We don't need history for simple PMID retrieval
    }

    if api_key:
        params["api_key"] = api_key

    # Attempt search with retries for transient failures
    last_error = None
    for attempt in range(MAX_RETRIES):
        try:
            response = requests.get(ESEARCH_URL, params=params, timeout=30)

            # Check for HTTP errors
            if response.status_code == 429:  # Rate limited
                logger.warning(
                    "Rate limited by PubMed, waiting %ds (attempt %d/%d)",
                    RETRY_BACKOFF_SECONDS * (attempt + 1),
                    attempt + 1,
                    MAX_RETRIES,
                )
                time.sleep(RETRY_BACKOFF_SECONDS * (attempt + 1))
                continue

            response.raise_for_status()

            # Parse the XML response
            return _parse_esearch_response(response.text, topic, query)

        except requests.exceptions.RequestException as e:
            last_error = e
            logger.warning(
                "Request failed (attempt %d/%d): %s",
                attempt + 1,
                MAX_RETRIES,
                str(e),
            )
            # Exponential backoff for network errors
            if attempt < MAX_RETRIES - 1:
                time.sleep(RETRY_BACKOFF_SECONDS * (attempt + 1))
            continue

    # All retries exhausted - return error result
    logger.error("All retries exhausted for topic '%s': %s", topic, last_error)
    return {
        "topic": topic,
        "query": query,
        "pmids": [],
        "total_count": 0,
        "error": str(last_error),
    }


def _parse_esearch_response(
    xml_text: str,
    topic: str,
    query: str,
) -> dict[str, Any]:
    """
    Parse esearch XML response and extract PMIDs and count.

    Example XML structure:
    <eSearchResult>
        <Count>124</Count>
        <IdList>
            <Id>12345678</Id>
            <Id>98765432</Id>
        </IdList>
    </eSearchResult>
    """
    try:
        root = ET.fromstring(xml_text)

        # Extract total count (total matches in PubMed)
        count_elem = root.find("Count")
        total_count = int(count_elem.text) if count_elem is not None else 0

        # Extract PMIDs from IdList
        pmids = []
        id_list = root.find("IdList")
        if id_list is not None:
            for id_elem in id_list.findall("Id"):
                if id_elem.text:
                    pmids.append(id_elem.text)

        return {
            "topic": topic,
            "query": query,
            "pmids": pmids,
            "total_count": total_count,
        }

    except ET.ParseError as e:
        # XML parsing failed - return error result
        return {
            "topic": topic,
            "query": query,
            "pmids": [],
            "total_count": 0,
            "error": f"XML parse error: {e}",
        }
