"""Async PubMed abstract fetching with parallel processing.

This module provides an async version of the fetch operation that can
process multiple PubMed requests concurrently while respecting rate limits.

Uses httpx for async HTTP requests and asyncio for concurrency.

MeSH (Medical Subject Headings) terms are controlled vocabulary terms assigned
by NLM indexers. They provide standardized topic classification and are useful
for filtering and supplementing LLM-based screening decisions.
"""

import asyncio
import xml.etree.ElementTree as ET
from typing import Any

import httpx

from ops.common.logging import get_logger
from ops.common.rate_limiter import create_ncbi_rate_limiter

logger = get_logger(__name__)

# PubMed E-utilities base URL
EFETCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"

# Batch size for efetch (max 200, we use 100 for safety)
BATCH_SIZE = 100

# Concurrency settings
MAX_CONCURRENT_REQUESTS = 3  # Conservative to respect rate limits
REQUEST_TIMEOUT = 60.0


async def transform_async(
    search_results: list[dict[str, Any]],
    *,
    api_key: str | None = None,
    batch_size: int = BATCH_SIZE,
    max_concurrent: int = MAX_CONCURRENT_REQUESTS,
) -> list[dict[str, Any]]:
    """
    Fetch article metadata for all PMIDs asynchronously.

    This is the async version of fetch.transform() that processes
    multiple batches concurrently for faster execution.

    Args:
        search_results: List of objects from search.transform(), each containing:
            - topic: str
            - pmids: list[str]
        api_key: Optional NCBI API key for higher rate limits.
        batch_size: Number of PMIDs to fetch per request (max 200).
        max_concurrent: Maximum concurrent requests.

    Returns:
        List of document objects with article metadata.
    """
    # Create rate limiter based on whether we have an API key
    rate_limiter = create_ncbi_rate_limiter(has_api_key=bool(api_key))

    # Collect all batches to process
    batches: list[tuple[str, list[str]]] = []  # (topic, pmids)

    for search_obj in search_results:
        topic = search_obj.get("topic", "")
        pmids = search_obj.get("pmids", [])

        if not pmids:
            continue

        # Split into batches
        for i in range(0, len(pmids), batch_size):
            batch = pmids[i : i + batch_size]
            batches.append((topic, batch))

    logger.info(
        "Fetching %d PMIDs in %d batches (max %d concurrent)",
        sum(len(b[1]) for b in batches),
        len(batches),
        max_concurrent,
    )

    # Process batches with controlled concurrency
    semaphore = asyncio.Semaphore(max_concurrent)
    documents: list[dict[str, Any]] = []

    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        tasks = [
            _fetch_batch_with_semaphore(
                client, semaphore, rate_limiter, topic, pmids, api_key
            )
            for topic, pmids in batches
        ]

        results = await asyncio.gather(*tasks, return_exceptions=True)

        for result in results:
            if isinstance(result, Exception):
                logger.error("Batch fetch failed: %s", result)
                continue
            documents.extend(result)

    logger.info("Fetched %d documents successfully", len(documents))
    return documents


async def _fetch_batch_with_semaphore(
    client: httpx.AsyncClient,
    semaphore: asyncio.Semaphore,
    rate_limiter,
    topic: str,
    pmids: list[str],
    api_key: str | None,
) -> list[dict[str, Any]]:
    """Fetch a batch with semaphore-controlled concurrency."""
    async with semaphore:
        # Acquire rate limit slot (blocking)
        rate_limiter.acquire()
        return await _fetch_batch_async(client, topic, pmids, api_key)


async def _fetch_batch_async(
    client: httpx.AsyncClient,
    topic: str,
    pmids: list[str],
    api_key: str | None,
) -> list[dict[str, Any]]:
    """
    Fetch metadata for a batch of PMIDs asynchronously.

    Returns a list of article dicts.
    """
    params = {
        "db": "pubmed",
        "id": ",".join(pmids),
        "rettype": "xml",
        "retmode": "xml",
    }

    if api_key:
        params["api_key"] = api_key

    try:
        response = await client.get(EFETCH_URL, params=params)
        response.raise_for_status()

        articles = _parse_efetch_response(response.text)

        # Attach topic and source to each article
        for article in articles:
            article["topic"] = topic
            article["source"] = "pubmed"

        return articles

    except httpx.HTTPError as e:
        logger.error("HTTP error fetching batch: %s", e)
        # Return error markers for each PMID
        return [
            {
                "pmid": pmid,
                "topic": topic,
                "title": "",
                "abstract": "",
                "journal": "",
                "year": 0,
                "mesh_terms": [],
                "source": "pubmed",
                "error": str(e),
            }
            for pmid in pmids
        ]


def _parse_efetch_response(xml_text: str) -> list[dict[str, Any]]:
    """Parse efetch XML and extract article metadata."""
    articles = []

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as e:
        logger.error("XML parse error: %s", e)
        return articles

    for article_elem in root.findall(".//PubmedArticle"):
        article = _parse_single_article(article_elem)
        if article:
            articles.append(article)

    return articles


def _parse_single_article(article_elem: ET.Element) -> dict[str, Any] | None:
    """Extract metadata from a single PubmedArticle element."""
    citation = article_elem.find("MedlineCitation")
    if citation is None:
        return None

    pmid_elem = citation.find("PMID")
    if pmid_elem is None or not pmid_elem.text:
        return None
    pmid = pmid_elem.text

    article = citation.find("Article")
    if article is None:
        return {
            "pmid": pmid,
            "title": "",
            "abstract": "",
            "journal": "",
            "year": 0,
            "mesh_terms": [],
        }

    # Title
    title_elem = article.find("ArticleTitle")
    title = _get_text_content(title_elem) if title_elem is not None else ""

    # Abstract
    abstract = _extract_abstract(article)

    # Journal name
    journal = ""
    journal_elem = article.find(".//Journal/Title")
    if journal_elem is not None and journal_elem.text:
        journal = journal_elem.text

    # Publication year
    year = _extract_year(article)

    # MeSH terms - extract from MedlineCitation
    mesh_terms = _extract_mesh_terms(citation)

    return {
        "pmid": pmid,
        "title": title,
        "abstract": abstract,
        "journal": journal,
        "year": year,
        "mesh_terms": mesh_terms,
    }


def _extract_abstract(article_elem: ET.Element) -> str:
    """Extract abstract text, handling structured abstracts."""
    abstract_elem = article_elem.find("Abstract")
    if abstract_elem is None:
        return ""

    parts = []
    for text_elem in abstract_elem.findall("AbstractText"):
        text = _get_text_content(text_elem)
        if not text:
            continue

        label = text_elem.get("Label")
        if label:
            parts.append(f"{label}: {text}")
        else:
            parts.append(text)

    return " ".join(parts)


def _extract_year(article_elem: ET.Element) -> int:
    """Extract publication year from various possible locations."""
    year_paths = [
        ".//Journal/JournalIssue/PubDate/Year",
        ".//Journal/JournalIssue/PubDate/MedlineDate",
        ".//ArticleDate/Year",
    ]

    for path in year_paths:
        elem = article_elem.find(path)
        if elem is not None and elem.text:
            year_str = elem.text[:4]
            try:
                return int(year_str)
            except ValueError:
                continue

    return 0


def _get_text_content(elem: ET.Element) -> str:
    """Extract all text content from an element, including nested tags."""
    if elem is None:
        return ""
    return "".join(elem.itertext()).strip()


def _extract_mesh_terms(citation_elem: ET.Element) -> list[dict[str, Any]]:
    """
    Extract MeSH terms from MedlineCitation element.

    MeSH (Medical Subject Headings) are controlled vocabulary terms
    assigned by NLM indexers. Each heading can have:
    - descriptor: The main MeSH term (e.g., "Heart Failure")
    - major_topic: Whether this is a major topic of the article
    - qualifiers: Subheadings that refine the descriptor (e.g., "therapy", "diagnosis")

    Args:
        citation_elem: MedlineCitation XML element.

    Returns:
        List of MeSH term dictionaries with descriptor, major_topic, and qualifiers.
    """
    mesh_terms = []

    mesh_heading_list = citation_elem.find("MeshHeadingList")
    if mesh_heading_list is None:
        return mesh_terms

    for heading in mesh_heading_list.findall("MeshHeading"):
        descriptor_elem = heading.find("DescriptorName")
        if descriptor_elem is None or not descriptor_elem.text:
            continue

        mesh_term = {
            "descriptor": descriptor_elem.text,
            "major_topic": descriptor_elem.get("MajorTopicYN", "N") == "Y",
            "qualifiers": [],
        }

        # Extract qualifiers (subheadings)
        for qualifier_elem in heading.findall("QualifierName"):
            if qualifier_elem.text:
                mesh_term["qualifiers"].append({
                    "name": qualifier_elem.text,
                    "major": qualifier_elem.get("MajorTopicYN", "N") == "Y",
                })

        mesh_terms.append(mesh_term)

    return mesh_terms


# Synchronous wrapper for compatibility
def transform(
    search_results: list[dict[str, Any]],
    *,
    api_key: str | None = None,
    batch_size: int = BATCH_SIZE,
    max_concurrent: int = MAX_CONCURRENT_REQUESTS,
) -> list[dict[str, Any]]:
    """
    Synchronous wrapper for transform_async.

    Use this when you need to call the async function from sync code.
    """
    return asyncio.run(
        transform_async(
            search_results,
            api_key=api_key,
            batch_size=batch_size,
            max_concurrent=max_concurrent,
        )
    )
