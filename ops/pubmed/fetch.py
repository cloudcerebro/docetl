"""PubMed abstract fetching via E-utilities (efetch.fcgi).

This module fetches article metadata (title, abstract, journal, year, MeSH terms)
for PMIDs returned by search.py.

MeSH (Medical Subject Headings) terms are controlled vocabulary terms assigned
by NLM indexers. They provide standardized topic classification and are useful
for filtering and supplementing LLM-based screening decisions.
"""

import time
import xml.etree.ElementTree as ET
from typing import Any

import requests

from ops.common.cache import get_cache
from ops.common.logging import get_logger

logger = get_logger(__name__)

# PubMed E-utilities base URL
EFETCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"

# Batch size: efetch supports up to 200 IDs per request
# We use 100 to be conservative and reduce timeout risk
BATCH_SIZE = 100

# Rate limiting: stay under 3 req/sec without API key
DEFAULT_DELAY_SECONDS = 0.34

# Retry configuration
MAX_RETRIES = 3
RETRY_BACKOFF_SECONDS = 2.0


def transform(
    search_results: list[dict[str, Any]],
    *,
    api_key: str | None = None,
    delay_seconds: float = DEFAULT_DELAY_SECONDS,
    batch_size: int = BATCH_SIZE,
    use_cache: bool = True,
) -> list[dict[str, Any]]:
    """
    Fetch article metadata for all PMIDs from search results.

    Args:
        search_results: List of objects from search.transform(), each containing:
            - topic: str
            - pmids: list[str]
        api_key: Optional NCBI API key for higher rate limits.
        delay_seconds: Delay between batch requests.
        batch_size: Number of PMIDs to fetch per request (max 200).
        use_cache: Whether to use caching for fetch results (default True).

    Returns:
        List of document objects, one per article:
            - topic: str
            - pmid: str
            - title: str
            - abstract: str (empty string if not available)
            - journal: str
            - year: int (0 if not parseable)
            - source: "pubmed"
    """
    documents = []
    request_count = 0
    cache_hits = 0
    total_pmids = sum(len(r.get("pmids", [])) for r in search_results)

    # Get cache instance
    cache = get_cache(enabled=use_cache)

    for search_obj in search_results:
        topic = search_obj.get("topic", "")
        pmids = search_obj.get("pmids", [])

        if not pmids:
            continue

        # Check cache for already-fetched documents
        if use_cache:
            cached_docs, missing_pmids = cache.get_fetch_batch(pmids)

            # Add cached documents with topic
            for doc in cached_docs:
                doc_copy = doc.copy()
                doc_copy["topic"] = topic
                documents.append(doc_copy)
            cache_hits += len(cached_docs)

            # Only fetch missing PMIDs
            pmids = missing_pmids

        if not pmids:
            continue

        # Process remaining PMIDs in batches
        for i in range(0, len(pmids), batch_size):
            batch = pmids[i : i + batch_size]

            # Rate limiting: delay before each request (except first)
            if request_count > 0:
                time.sleep(delay_seconds)
            request_count += 1

            articles = _fetch_batch(batch, api_key=api_key)

            # Cache and attach metadata
            for article in articles:
                # Cache the document (without topic, since topic is per-search)
                if use_cache:
                    cache.set_fetch(article.get("pmid", ""), article)

                article["topic"] = topic
                article["source"] = "pubmed"
                documents.append(article)

    if cache_hits > 0:
        logger.info(
            "Fetch complete: %d documents (%d from cache, %d fetched)",
            len(documents),
            cache_hits,
            len(documents) - cache_hits,
        )

    return documents


def _fetch_batch(
    pmids: list[str],
    *,
    api_key: str | None = None,
) -> list[dict[str, Any]]:
    """
    Fetch metadata for a batch of PMIDs with retry logic.

    Returns a list of article dicts. On complete failure, returns empty list.
    """
    params = {
        "db": "pubmed",
        "id": ",".join(pmids),  # Comma-separated PMIDs
        "rettype": "xml",
        "retmode": "xml",
    }

    if api_key:
        params["api_key"] = api_key

    last_error = None
    for attempt in range(MAX_RETRIES):
        try:
            response = requests.get(EFETCH_URL, params=params, timeout=60)

            if response.status_code == 429:  # Rate limited
                time.sleep(RETRY_BACKOFF_SECONDS * (attempt + 1))
                continue

            response.raise_for_status()
            return _parse_efetch_response(response.text)

        except requests.exceptions.RequestException as e:
            last_error = e
            if attempt < MAX_RETRIES - 1:
                time.sleep(RETRY_BACKOFF_SECONDS * (attempt + 1))
            continue

    # All retries exhausted - return error markers for each PMID
    return [
        {
            "pmid": pmid,
            "title": "",
            "abstract": "",
            "journal": "",
            "year": 0,
            "mesh_terms": [],
            "error": str(last_error),
        }
        for pmid in pmids
    ]


def _parse_efetch_response(xml_text: str) -> list[dict[str, Any]]:
    """
    Parse efetch XML and extract article metadata.

    PubMed XML structure (simplified):
    <PubmedArticleSet>
        <PubmedArticle>
            <MedlineCitation>
                <PMID>12345678</PMID>
                <Article>
                    <Journal>
                        <Title>Journal Name</Title>
                        <JournalIssue>
                            <PubDate>
                                <Year>2022</Year>
                            </PubDate>
                        </JournalIssue>
                    </Journal>
                    <ArticleTitle>The Article Title</ArticleTitle>
                    <Abstract>
                        <AbstractText>The abstract content...</AbstractText>
                    </Abstract>
                </Article>
            </MedlineCitation>
        </PubmedArticle>
    </PubmedArticleSet>
    """
    articles = []

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return articles

    # Find all PubmedArticle elements
    for article_elem in root.findall(".//PubmedArticle"):
        article = _parse_single_article(article_elem)
        if article:
            articles.append(article)

    return articles


def _parse_single_article(article_elem: ET.Element) -> dict[str, Any] | None:
    """
    Extract metadata from a single PubmedArticle element.

    Returns None if PMID cannot be found (required field).
    """
    citation = article_elem.find("MedlineCitation")
    if citation is None:
        return None

    # PMID is required
    pmid_elem = citation.find("PMID")
    if pmid_elem is None or not pmid_elem.text:
        return None
    pmid = pmid_elem.text

    # Navigate to Article element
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

    # Abstract - may have multiple AbstractText elements (structured abstracts)
    abstract = _extract_abstract(article)

    # Journal name
    journal = ""
    journal_elem = article.find(".//Journal/Title")
    if journal_elem is not None and journal_elem.text:
        journal = journal_elem.text

    # Publication year - try multiple locations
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
    """
    Extract abstract text, handling structured abstracts.

    Structured abstracts have multiple <AbstractText> elements with labels
    like "BACKGROUND", "METHODS", "RESULTS", "CONCLUSIONS".
    We concatenate them with their labels preserved.
    """
    abstract_elem = article_elem.find("Abstract")
    if abstract_elem is None:
        return ""

    parts = []
    for text_elem in abstract_elem.findall("AbstractText"):
        text = _get_text_content(text_elem)
        if not text:
            continue

        # Check for label (structured abstract)
        label = text_elem.get("Label")
        if label:
            parts.append(f"{label}: {text}")
        else:
            parts.append(text)

    return " ".join(parts)


def _extract_year(article_elem: ET.Element) -> int:
    """
    Extract publication year from various possible locations.

    PubMed stores dates in different places depending on article type.
    We try multiple paths in order of preference.
    """
    # Try PubDate/Year first (most common)
    year_paths = [
        ".//Journal/JournalIssue/PubDate/Year",
        ".//Journal/JournalIssue/PubDate/MedlineDate",  # Sometimes "2022 Jan-Feb"
        ".//ArticleDate/Year",
    ]

    for path in year_paths:
        elem = article_elem.find(path)
        if elem is not None and elem.text:
            # Handle MedlineDate format: extract first 4 digits
            year_str = elem.text[:4]
            try:
                return int(year_str)
            except ValueError:
                continue

    return 0


def _get_text_content(elem: ET.Element) -> str:
    """
    Extract all text content from an element, including nested tags.

    Some PubMed fields contain inline markup like <i>, <b>, <sup>.
    This extracts all text recursively.
    """
    if elem is None:
        return ""

    # itertext() yields all text including from nested elements
    return "".join(elem.itertext()).strip()


def _extract_mesh_terms(citation_elem: ET.Element) -> list[dict[str, Any]]:
    """
    Extract MeSH terms from MedlineCitation element.

    MeSH (Medical Subject Headings) are controlled vocabulary terms
    assigned by NLM indexers. Each heading can have:
    - descriptor: The main MeSH term (e.g., "Heart Failure")
    - major_topic: Whether this is a major topic of the article
    - qualifiers: Subheadings that refine the descriptor (e.g., "therapy", "diagnosis")

    PubMed XML structure:
    <MeshHeadingList>
        <MeshHeading>
            <DescriptorName UI="D006333" MajorTopicYN="Y">Heart Failure</DescriptorName>
            <QualifierName UI="Q000628" MajorTopicYN="Y">therapy</QualifierName>
        </MeshHeading>
    </MeshHeadingList>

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
