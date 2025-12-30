"""PMID-based deduplication for literature review pipeline.

This module provides deduplication functionality that:
1. Removes duplicate documents by PMID
2. Tracks which topics matched each paper
3. Preserves all document fields from first occurrence

Usage:
    from ops.common.dedup import deduplicate_by_pmid

    documents, stats = deduplicate_by_pmid(fetched_documents)
    print(f"Removed {stats['duplicates_removed']} duplicates")
"""

from typing import Any

from ops.common.logging import get_logger

logger = get_logger(__name__)


def deduplicate_by_pmid(
    documents: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    Deduplicate documents by PMID, tracking topic associations.

    When the same PMID appears multiple times (from different topic searches),
    this function:
    1. Keeps only the first occurrence of each document
    2. Collects all topics that matched into a `topics` list
    3. Converts single `topic` field to `topics` list

    Args:
        documents: List of document dicts, each with:
            - pmid: str (required for dedup)
            - topic: str (will be converted to topics list)
            - Other fields preserved from first occurrence

    Returns:
        Tuple of (deduplicated_documents, statistics)

        deduplicated_documents: List with unique PMIDs, each having:
            - topics: list[str] of all matching topics
            - All other fields from first occurrence

        statistics: Dict with:
            - total_input: Number of input documents
            - unique_pmids: Number of unique papers
            - duplicates_removed: Number of duplicates removed
            - topic_distribution: Dict mapping topic to count

    Example:
        >>> docs = [
        ...     {"pmid": "123", "topic": "telemedicine", "title": "Study A"},
        ...     {"pmid": "123", "topic": "remote monitoring", "title": "Study A"},
        ...     {"pmid": "456", "topic": "telemedicine", "title": "Study B"},
        ... ]
        >>> deduped, stats = deduplicate_by_pmid(docs)
        >>> len(deduped)
        2
        >>> deduped[0]["topics"]
        ['telemedicine', 'remote monitoring']
        >>> stats["duplicates_removed"]
        1
    """
    if not documents:
        return [], {
            "total_input": 0,
            "unique_pmids": 0,
            "duplicates_removed": 0,
            "topic_distribution": {},
        }

    seen: dict[str, dict[str, Any]] = {}
    topic_counts: dict[str, int] = {}

    for doc in documents:
        pmid = doc.get("pmid")
        topic = doc.get("topic", "unknown")

        # Track topic distribution
        topic_counts[topic] = topic_counts.get(topic, 0) + 1

        # Handle documents without PMID (shouldn't happen, but be safe)
        if not pmid:
            logger.warning("Document without PMID encountered, skipping dedup")
            # Generate a unique key for documents without PMID
            pmid = f"_no_pmid_{len(seen)}"

        if pmid in seen:
            # Duplicate - add topic if not already present
            if topic not in seen[pmid]["topics"]:
                seen[pmid]["topics"].append(topic)
        else:
            # First occurrence - create new entry
            new_doc = {k: v for k, v in doc.items() if k != "topic"}
            new_doc["topics"] = [topic]
            seen[pmid] = new_doc

    # Calculate statistics
    total_input = len(documents)
    unique_pmids = len(seen)
    duplicates_removed = total_input - unique_pmids

    stats = {
        "total_input": total_input,
        "unique_pmids": unique_pmids,
        "duplicates_removed": duplicates_removed,
        "topic_distribution": topic_counts,
    }

    if duplicates_removed > 0:
        logger.info(
            f"Deduplication: {total_input} → {unique_pmids} "
            f"({duplicates_removed} duplicates removed)"
        )

    return list(seen.values()), stats


def get_papers_by_topic(
    deduplicated_documents: list[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    """
    Group deduplicated documents by topic.

    Useful for generating topic-based reports where papers may appear
    under multiple topics.

    Args:
        deduplicated_documents: Documents with `topics` list field

    Returns:
        Dict mapping topic name to list of papers matching that topic

    Example:
        >>> docs = [
        ...     {"pmid": "123", "topics": ["A", "B"], "title": "Study 1"},
        ...     {"pmid": "456", "topics": ["A"], "title": "Study 2"},
        ... ]
        >>> by_topic = get_papers_by_topic(docs)
        >>> len(by_topic["A"])
        2
        >>> len(by_topic["B"])
        1
    """
    by_topic: dict[str, list[dict[str, Any]]] = {}

    for doc in deduplicated_documents:
        topics = doc.get("topics", ["unknown"])
        for topic in topics:
            if topic not in by_topic:
                by_topic[topic] = []
            by_topic[topic].append(doc)

    return by_topic


def dedup_summary(stats: dict[str, Any]) -> str:
    """
    Generate a human-readable summary of deduplication results.

    Args:
        stats: Statistics dict from deduplicate_by_pmid()

    Returns:
        Formatted summary string
    """
    lines = [
        f"Deduplication Summary:",
        f"  Total documents: {stats['total_input']}",
        f"  Unique papers: {stats['unique_pmids']}",
        f"  Duplicates removed: {stats['duplicates_removed']}",
    ]

    if stats.get("topic_distribution"):
        lines.append("  Papers by topic:")
        for topic, count in sorted(stats["topic_distribution"].items()):
            lines.append(f"    - {topic}: {count}")

    return "\n".join(lines)