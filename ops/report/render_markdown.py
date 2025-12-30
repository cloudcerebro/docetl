"""Markdown report generator for research extraction results.

This module converts structured extraction results into a clean,
human-readable Markdown report suitable for non-technical stakeholders
such as healthcare leadership or research committees.

Formatting decisions:
- Clear heading hierarchy (H1 for title, H2 for topics, H3 for papers)
- Bullet points for quick scanning of extracted fields
- Evidence quotes in blockquotes for visual distinction
- PubMed links for easy reference lookup
- "Not reported" for null values (clear, non-technical language)
- Confidence displayed as percentage for intuitive understanding
"""

from collections import defaultdict
from datetime import datetime
from typing import Any


# PubMed article URL template
PUBMED_URL = "https://pubmed.ncbi.nlm.nih.gov/{pmid}/"


def transform(extractions: list[dict[str, Any]]) -> str:
    """
    Generate a Markdown report from extraction results.

    Args:
        extractions: List of extraction result objects from llm_extract.transform(),
            each containing:
            - topic: str
            - pmid: str
            - extracted: dict with population, intervention, study_design, outcomes
            - confidence: float (0.0 to 1.0)
            - source: str

    Returns:
        A formatted Markdown string ready for display or export.
    """
    # Group extractions by topic
    by_topic = _group_by_topic(extractions)

    # Build report sections
    sections = []

    # Header
    sections.append(_render_header(len(extractions), len(by_topic)))

    # Render each topic group
    for topic, papers in sorted(by_topic.items()):
        sections.append(_render_topic_section(topic, papers))

    # Footer
    sections.append(_render_footer())

    return "\n\n".join(sections)


def _group_by_topic(extractions: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Group extraction results by topic."""
    by_topic: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in extractions:
        topic = item.get("topic", "Unknown Topic")
        by_topic[topic].append(item)
    return dict(by_topic)


def _render_header(total_papers: int, total_topics: int) -> str:
    """Render report header with title and summary."""
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")

    return f"""# Research Literature Extraction Report

**Generated:** {timestamp}

**Summary:** {total_papers} paper(s) extracted across {total_topics} topic(s)

---"""


def _render_topic_section(topic: str, papers: list[dict[str, Any]]) -> str:
    """Render a single topic section with all its papers."""
    lines = []

    # Topic heading
    lines.append(f"## {topic}")
    lines.append(f"*{len(papers)} paper(s) in this topic*")

    # Render each paper
    for paper in papers:
        lines.append(_render_paper(paper))

    return "\n\n".join(lines)


def _render_paper(paper: dict[str, Any]) -> str:
    """Render a single paper's extraction results."""
    pmid = paper.get("pmid", "Unknown")
    confidence = paper.get("confidence", 0.0)
    extracted = paper.get("extracted", {})

    # Paper heading with PubMed link
    pubmed_link = PUBMED_URL.format(pmid=pmid)
    lines = [f"### PMID: [{pmid}]({pubmed_link})"]

    # Confidence as percentage
    confidence_pct = int(confidence * 100)
    confidence_label = _confidence_label(confidence)
    lines.append(f"**Extraction Confidence:** {confidence_pct}% ({confidence_label})")

    # Extracted fields
    lines.append("")
    lines.append("#### Extracted Information")
    lines.append("")

    # Study design
    study_design = _get_field(extracted, "study_design")
    lines.append(f"- **Study Design:** {study_design['display']}")

    # Population
    population = _get_field(extracted, "population")
    lines.append(f"- **Population:** {population['display']}")

    # Intervention
    intervention = _get_field(extracted, "intervention")
    lines.append(f"- **Intervention:** {intervention['display']}")

    # Outcomes
    outcomes = _get_field(extracted, "outcomes")
    lines.append(f"- **Outcomes:** {outcomes['display']}")

    # Evidence section (only if any evidence exists)
    evidence_items = [
        ("Study Design", study_design),
        ("Population", population),
        ("Intervention", intervention),
        ("Outcomes", outcomes),
    ]

    evidence_quotes = [
        (label, item)
        for label, item in evidence_items
        if item["evidence"]
    ]

    if evidence_quotes:
        lines.append("")
        lines.append("#### Supporting Evidence")
        lines.append("")
        for label, item in evidence_quotes:
            section_note = f" *(from {item['section']})*" if item["section"] else ""
            lines.append(f"**{label}**{section_note}:")
            lines.append(f"> {item['evidence']}")
            lines.append("")

    return "\n".join(lines)


def _get_field(extracted: dict[str, Any], field_name: str) -> dict[str, Any]:
    """
    Extract a field's value, evidence, and section with null handling.

    Returns dict with:
        - display: string to show (value or "Not reported")
        - evidence: string or None
        - section: string or None
    """
    field_data = extracted.get(field_name, {})

    if not isinstance(field_data, dict):
        return {"display": "Not reported", "evidence": None, "section": None}

    value = field_data.get("value")
    evidence = field_data.get("evidence")
    section = field_data.get("section")

    return {
        "display": value if value else "Not reported",
        "evidence": evidence,
        "section": section,
    }


def _confidence_label(confidence: float) -> str:
    """Convert confidence score to human-readable label."""
    if confidence >= 0.8:
        return "High"
    elif confidence >= 0.5:
        return "Medium"
    else:
        return "Low"


def _render_footer() -> str:
    """Render report footer."""
    return """---

*This report was generated automatically from PubMed literature extraction.
Evidence quotes are verbatim from article abstracts. Please verify findings
against original publications before making clinical or policy decisions.*"""
