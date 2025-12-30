"""PubMed query builder for systematic literature reviews.

This module converts user configuration into PubMed-compatible search queries.
It supports:
- Multiple field tags (Title/Abstract, Title, MeSH, etc.)
- Date range filtering (explicit year ranges and relative dates)
- Proper separation of content vs publication type exclusions
- Configuration validation
- Query preview logging
"""

from datetime import datetime, timedelta
from typing import Any

from ops.common.logging import get_logger

logger = get_logger(__name__)


# =============================================================================
# Constants
# =============================================================================

# PubMed field tags for different search types
FIELD_TAGS = {
    "title_abstract": "[Title/Abstract]",
    "title": "[Title]",
    "mesh": "[MeSH Terms]",
    "keywords": "[Other Term]",
    "author": "[Author]",
    "journal": "[Journal]",
    "publication_type": "[Publication Type]",
    "substance": "[Substance Name]",
    "all": "[All Fields]",
}

# Known publication types (these use [Publication Type] field)
PUBLICATION_TYPES = {
    "editorial", "letter", "comment", "commentary", "review",
    "case reports", "clinical trial", "meta-analysis", "systematic review",
    "randomized controlled trial", "observational study", "practice guideline",
    "retracted publication", "published erratum",
}

# Supported relative date options
RELATIVE_DATE_OPTIONS = {
    "last_5_years": 5 * 365,
    "last_3_years": 3 * 365,
    "last_2_years": 2 * 365,
    "last_1_year": 365,
    "last_6_months": 180,
    "last_3_months": 90,
    "last_30_days": 30,
}


# =============================================================================
# Validation
# =============================================================================

def validate_config(config: dict[str, Any]) -> list[str]:
    """
    Validate configuration before query building.

    Args:
        config: The configuration dictionary to validate.

    Returns:
        List of validation error messages. Empty list if valid.
    """
    errors = []

    # Check for topics
    topics = config.get("topics", [])
    if not topics:
        errors.append("No topics defined in configuration")

    for i, topic in enumerate(topics):
        topic_id = topic.get("name", f"topic[{i}]")

        # Check topic name
        if not topic.get("name"):
            errors.append(f"Topic at index {i} is missing 'name'")

        # Validate date ranges
        filters = topic.get("filters", {}) or config.get("filters", {})
        date_range = filters.get("date_range", {})

        if date_range:
            # Check for valid relative date option
            if "relative" in date_range:
                relative = date_range["relative"]
                if relative not in RELATIVE_DATE_OPTIONS:
                    errors.append(
                        f"Topic '{topic_id}': Unknown relative date '{relative}'. "
                        f"Valid options: {list(RELATIVE_DATE_OPTIONS.keys())}"
                    )

            # Check explicit date range validity
            year_from = date_range.get("from")
            year_to = date_range.get("to")

            if year_from and year_to:
                if year_from > year_to:
                    errors.append(
                        f"Topic '{topic_id}': Invalid date range - "
                        f"'from' ({year_from}) is greater than 'to' ({year_to})"
                    )

            # Validate year values
            current_year = datetime.now().year
            if year_from and (year_from < 1900 or year_from > current_year + 1):
                errors.append(
                    f"Topic '{topic_id}': Invalid 'from' year: {year_from}"
                )
            if year_to and (year_to < 1900 or year_to > current_year + 1):
                errors.append(
                    f"Topic '{topic_id}': Invalid 'to' year: {year_to}"
                )

    return errors


# =============================================================================
# Query Building Helpers
# =============================================================================

def _build_term_query(term: str, field: str = "title_abstract") -> str:
    """
    Build query for a single term with specified field.

    Args:
        term: The search term.
        field: The field type (key from FIELD_TAGS).

    Returns:
        Formatted query string like '"term"[Title/Abstract]'.
    """
    field_tag = FIELD_TAGS.get(field, "[Title/Abstract]")

    # Quote multi-word phrases for exact matching
    if " " in term and not term.startswith('"'):
        term = f'"{term}"'
    elif not term.startswith('"'):
        term = f'"{term}"'

    return f"{term}{field_tag}"


def _build_date_filter(date_config: dict[str, Any]) -> str | None:
    """
    Build PubMed date filter from configuration.

    Supports:
    - Explicit year range: {"from": 2020, "to": 2024}
    - Relative dates: {"relative": "last_5_years"}

    Args:
        date_config: Date configuration dictionary.

    Returns:
        Date filter query string, or None if no date config.
    """
    if not date_config:
        return None

    today = datetime.now()

    # Option 1: Relative dates
    if "relative" in date_config:
        relative = date_config["relative"]
        days = RELATIVE_DATE_OPTIONS.get(relative)

        if days is None:
            raise ValueError(f"Unknown relative date option: {relative}")

        start_date = today - timedelta(days=days)
        start_year = start_date.year
        end_year = today.year

    # Option 2: Explicit year range
    else:
        start_year = date_config.get("from", 1900)
        end_year = date_config.get("to", today.year)

    return f'("{start_year}"[Date - Publication] : "{end_year}"[Date - Publication])'


def _build_search_terms_query(search_terms: dict[str, Any]) -> list[str]:
    """
    Build query parts from structured search terms.

    Args:
        search_terms: Dictionary with keys like 'primary', 'mesh', 'title_only'.

    Returns:
        List of query parts.
    """
    query_parts = []

    # Primary terms (Title/Abstract)
    primary = search_terms.get("primary", [])
    if primary:
        terms = [_build_term_query(t, "title_abstract") for t in primary]
        query_parts.append(f"({' OR '.join(terms)})")

    # MeSH terms
    mesh = search_terms.get("mesh", [])
    if mesh:
        terms = [_build_term_query(t, "mesh") for t in mesh]
        query_parts.append(f"({' OR '.join(terms)})")

    # Title only (high precision)
    title_only = search_terms.get("title_only", [])
    if title_only:
        terms = [_build_term_query(t, "title") for t in title_only]
        query_parts.append(f"({' OR '.join(terms)})")

    # Keywords
    keywords = search_terms.get("keywords", [])
    if keywords:
        terms = [_build_term_query(t, "keywords") for t in keywords]
        query_parts.append(f"({' OR '.join(terms)})")

    return query_parts


def _build_exclude_query(exclude_terms: dict[str, Any] | list[str]) -> str | None:
    """
    Build exclusion query with proper field separation.

    Fixes the bug where all exclusions used [Publication Type].
    Now properly separates:
    - Content exclusions → [Title/Abstract]
    - Publication type exclusions → [Publication Type]

    Args:
        exclude_terms: Either a dict with 'content' and 'publication_type' keys,
                      or a list of terms (legacy format).

    Returns:
        NOT query string, or None if no exclusions.
    """
    exclude_parts = []

    # Handle new structured format
    if isinstance(exclude_terms, dict):
        # Content exclusions (search in Title/Abstract)
        content = exclude_terms.get("content", [])
        if content:
            terms = [_build_term_query(t, "title_abstract") for t in content]
            exclude_parts.append(f"({' OR '.join(terms)})")

        # Publication type exclusions
        pub_types = exclude_terms.get("publication_type", [])
        if pub_types:
            terms = [_build_term_query(t, "publication_type") for t in pub_types]
            exclude_parts.append(f"({' OR '.join(terms)})")

    # Handle legacy list format (with smart detection)
    elif isinstance(exclude_terms, list) and exclude_terms:
        content_excludes = []
        pubtype_excludes = []

        for term in exclude_terms:
            # Check if this looks like a publication type
            if term.lower() in PUBLICATION_TYPES:
                pubtype_excludes.append(term)
            else:
                content_excludes.append(term)

        if content_excludes:
            terms = [_build_term_query(t, "title_abstract") for t in content_excludes]
            exclude_parts.append(f"({' OR '.join(terms)})")

        if pubtype_excludes:
            terms = [_build_term_query(t, "publication_type") for t in pubtype_excludes]
            exclude_parts.append(f"({' OR '.join(terms)})")

    if not exclude_parts:
        return None

    return f"NOT ({' OR '.join(exclude_parts)})"


def _build_language_filter(languages: str | list[str]) -> str | None:
    """
    Build language filter supporting single or multiple languages.

    Args:
        languages: Single language string or list of languages.

    Returns:
        Language filter query string, or None if no languages.
    """
    if not languages:
        return None

    if isinstance(languages, str):
        return f"{languages}[Language]"

    # Multiple languages - OR them together
    lang_queries = [f"{lang}[Language]" for lang in languages]
    return f"({' OR '.join(lang_queries)})"


# =============================================================================
# Main Transform Function
# =============================================================================

def transform(config: dict[str, Any]) -> list[dict[str, Any]]:
    """
    Transform a configuration into PubMed search queries.

    Supports both legacy format and enhanced structured format.

    Legacy format:
        topics:
          - name: "topic name"
            include: ["term1", "term2"]
            exclude: ["term3"]
        filters:
          year_from: 2018
          language: "english"
          humans_only: true

    Enhanced format:
        topics:
          - name: "topic name"
            search_terms:
              primary: ["term1", "term2"]
              mesh: ["MeSH Term"]
              title_only: ["term3"]
            exclude_terms:
              content: ["pediatric", "animal"]
              publication_type: ["Editorial", "Letter"]
            filters:
              date_range:
                from: 2020
                to: 2024
                # OR: relative: "last_5_years"
              languages: ["english", "french"]
              humans_only: true

    Args:
        config: Configuration dictionary.

    Returns:
        List of query dicts with 'topic', 'query', and 'max_results' keys.

    Raises:
        ValueError: If configuration validation fails.
    """
    # Validate configuration
    errors = validate_config(config)
    if errors:
        error_msg = "Configuration validation failed:\n" + "\n".join(f"  - {e}" for e in errors)
        logger.error(error_msg)
        raise ValueError(error_msg)

    topics = config.get("topics", [])
    global_filters = config.get("filters", {})
    max_results = config.get("max_results_per_topic", 100)

    queries = []

    for topic in topics:
        query_parts = []
        topic_name = topic.get("name", "")

        # Get filters (topic-level or global)
        filters = topic.get("filters", {}) or global_filters

        # === Build search terms ===

        # Check for enhanced format first
        if "search_terms" in topic:
            search_parts = _build_search_terms_query(topic["search_terms"])
            query_parts.extend(search_parts)
        else:
            # Legacy format: main topic + include terms
            if topic_name:
                query_parts.append(f'("{topic_name}"[Title/Abstract])')

            include_terms = topic.get("include", [])
            if include_terms:
                terms = [_build_term_query(t, "title_abstract") for t in include_terms]
                query_parts.append(f"({' OR '.join(terms)})")

        # === Build exclusions ===

        # Check for enhanced format first
        if "exclude_terms" in topic:
            exclude_query = _build_exclude_query(topic["exclude_terms"])
        else:
            # Legacy format
            exclude_query = _build_exclude_query(topic.get("exclude", []))

        if exclude_query:
            query_parts.append(exclude_query)

        # === Apply filters ===

        # Date filter (enhanced or legacy)
        date_range = filters.get("date_range", {})
        if date_range:
            date_filter = _build_date_filter(date_range)
            if date_filter:
                query_parts.append(date_filter)
        elif filters.get("year_from"):
            # Legacy format: year_from only
            year_from = filters["year_from"]
            year_to = filters.get("year_to", datetime.now().year)
            query_parts.append(
                f'("{year_from}"[Date - Publication] : "{year_to}"[Date - Publication])'
            )

        # Language filter (enhanced or legacy)
        languages = filters.get("languages") or filters.get("language")
        lang_filter = _build_language_filter(languages)
        if lang_filter:
            query_parts.append(lang_filter)

        # Humans only filter
        if filters.get("humans_only"):
            query_parts.append("humans[MeSH Terms]")

        # === Combine all parts ===
        full_query = " AND ".join(query_parts)

        # Log query summary
        logger.info(f"Built query for topic: '{topic_name}'")
        if "search_terms" in topic:
            logger.debug(f"  Search terms: {topic['search_terms']}")
        else:
            logger.debug(f"  Include: {topic.get('include', [])}")
        logger.debug(f"  Exclusions: {topic.get('exclude_terms', topic.get('exclude', []))}")
        logger.debug(f"  Filters: {filters}")
        logger.debug(f"  Query: {full_query[:150]}{'...' if len(full_query) > 150 else ''}")

        queries.append({
            "topic": topic_name,
            "query": full_query,
            "max_results": topic.get("max_results", max_results),
        })

    logger.info(f"Generated {len(queries)} PubMed queries")
    return queries


# =============================================================================
# Utility Functions
# =============================================================================

def preview_query(config: dict[str, Any]) -> str:
    """
    Generate a human-readable preview of the queries that would be built.

    Args:
        config: Configuration dictionary.

    Returns:
        Formatted string showing query details.
    """
    lines = ["=" * 60, "QUERY PREVIEW", "=" * 60]

    try:
        queries = transform(config)
        for q in queries:
            lines.append(f"\nTopic: {q['topic']}")
            lines.append(f"Max Results: {q['max_results']}")
            lines.append(f"Query:\n  {q['query']}")
            lines.append("-" * 40)
    except ValueError as e:
        lines.append(f"\nValidation Error: {e}")

    return "\n".join(lines)
