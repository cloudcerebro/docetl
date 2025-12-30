"""PRISMA flow diagram generation for systematic literature reviews.

PRISMA (Preferred Reporting Items for Systematic Reviews and Meta-Analyses)
flow diagrams are required for transparent reporting of systematic reviews.

This module generates PRISMA 2020 compliant flow diagrams showing the flow
of records through the identification, screening, and inclusion stages.

Output formats:
- Text: ASCII art representation
- Markdown: Formatted markdown with boxes
- SVG: Scalable vector graphics (requires additional dependencies)

Usage:
    from ops.report.prisma import generate_prisma_diagram, PRISMAStats

    stats = PRISMAStats(
        records_identified=1000,
        records_after_dedup=850,
        records_screened=850,
        records_excluded_prefilter=100,
        records_for_llm_screen=750,
        records_excluded_llm=500,
        records_included=250,
    )

    # Generate text diagram
    diagram = generate_prisma_diagram(stats, format="text")

    # Generate markdown diagram
    md_diagram = generate_prisma_diagram(stats, format="markdown")
"""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class PRISMAStats:
    """Statistics for PRISMA flow diagram generation.

    Attributes:
        records_identified: Total records found from database search or PDFs loaded
        records_after_dedup: Records remaining after deduplication
        records_screened: Records screened (title/abstract)
        records_excluded_prefilter: Records excluded by rule-based pre-filter
        records_for_llm_screen: Records sent to LLM screening
        records_excluded_llm: Records excluded by LLM screening
        records_included: Final records included in review

        # Optional breakdown fields
        prefilter_reasons: Breakdown of pre-filter exclusion reasons
        llm_exclusion_reasons: Breakdown of LLM exclusion reasons
        topics: List of search topics
        databases: List of databases searched (default: ["PubMed"])
        source: Source label for the diagram (e.g., "PubMed" or "Uploaded PDFs")
    """

    records_identified: int = 0
    records_after_dedup: int = 0
    records_screened: int = 0
    records_excluded_prefilter: int = 0
    records_for_llm_screen: int = 0
    records_excluded_llm: int = 0
    records_included: int = 0

    # Optional breakdown
    prefilter_reasons: dict[str, int] = field(default_factory=dict)
    llm_exclusion_reasons: dict[str, int] = field(default_factory=dict)
    topics: list[str] = field(default_factory=list)
    databases: list[str] = field(default_factory=lambda: ["PubMed"])
    source: str = "PubMed"  # Source label: "PubMed" or "Uploaded PDFs"

    @classmethod
    def from_pipeline_stats(cls, stats: dict[str, Any]) -> "PRISMAStats":
        """Create PRISMAStats from pipeline statistics dictionary.

        Args:
            stats: Pipeline statistics from run_literature_review()

        Returns:
            PRISMAStats instance
        """
        # Determine source and records_identified based on pipeline mode
        is_pdf_mode = stats.get("source") == "pdf"
        if is_pdf_mode:
            records_identified = stats.get("pdf_loaded", 0)
            source = "Uploaded PDFs"
        else:
            records_identified = stats.get("searched", 0)
            source = "PubMed"

        return cls(
            records_identified=records_identified,
            records_after_dedup=stats.get("unique_papers", stats.get("fetched", 0) - stats.get("duplicates_removed", 0)),
            records_screened=stats.get("unique_papers", stats.get("fetched", 0)),
            records_excluded_prefilter=stats.get("prefilter_excluded", 0),
            records_for_llm_screen=stats.get("llm_screened", 0),
            records_excluded_llm=stats.get("llm_screened", 0) - stats.get("included", 0),
            records_included=stats.get("included", 0),
            source=source,
        )


def generate_prisma_diagram(
    stats: PRISMAStats,
    format: str = "text",
    title: str = "PRISMA 2020 Flow Diagram",
) -> str:
    """
    Generate a PRISMA flow diagram from statistics.

    Args:
        stats: PRISMAStats object with counts at each stage
        format: Output format - "text", "markdown", or "svg"
        title: Title for the diagram

    Returns:
        Formatted diagram string

    Raises:
        ValueError: If format is not supported
    """
    if format == "text":
        return _generate_text_diagram(stats, title)
    elif format == "markdown":
        return _generate_markdown_diagram(stats, title)
    elif format == "svg":
        return _generate_svg_diagram(stats, title)
    else:
        raise ValueError(f"Unsupported format: {format}. Use 'text', 'markdown', or 'svg'")


def _generate_text_diagram(stats: PRISMAStats, title: str) -> str:
    """Generate ASCII art PRISMA diagram."""
    duplicates = stats.records_identified - stats.records_after_dedup

    # Use source field for display, fallback to databases list
    source_label = stats.source if stats.source else ', '.join(stats.databases)

    lines = [
        f"{'=' * 70}",
        f"{title:^70}",
        f"{'=' * 70}",
        "",
        "                         IDENTIFICATION",
        "    +---------------------------------------------------------+",
        f"    |  Records identified from:                               |",
        f"    |  {source_label:<54} |",
        f"    |  (n = {stats.records_identified:<48})|",
        "    +---------------------------------------------------------+",
        "                                |",
        "                                v",
        "    +---------------------------------------------------------+",
        f"    |  Records removed before screening:                      |",
        f"    |    Duplicate records (n = {duplicates:<27})|",
        "    +---------------------------------------------------------+",
        "                                |",
        "                                v",
        "",
        "                           SCREENING",
        "    +---------------------------------------------------------+",
        f"    |  Records screened                                       |",
        f"    |  (n = {stats.records_screened:<48})|",
        "    +---------------------------------------------------------+",
        "                      |                   |",
        "                      v                   v",
        "    +---------------------------+  +---------------------------+",
        f"    | Pre-filter excluded       |  | Records for LLM screen   |",
        f"    | (n = {stats.records_excluded_prefilter:<20})|  | (n = {stats.records_for_llm_screen:<19})|",
        "    +---------------------------+  +---------------------------+",
        "                                              |",
        "                                              v",
        "                                   +---------------------------+",
        f"                                   | LLM screening excluded   |",
        f"                                   | (n = {stats.records_excluded_llm:<19})|",
        "                                   +---------------------------+",
        "                                              |",
        "                                              v",
        "",
        "                            INCLUDED",
        "    +---------------------------------------------------------+",
        f"    |  Studies included in review                             |",
        f"    |  (n = {stats.records_included:<48})|",
        "    +---------------------------------------------------------+",
        "",
        f"{'=' * 70}",
    ]

    return "\n".join(lines)


def _generate_markdown_diagram(stats: PRISMAStats, title: str) -> str:
    """Generate Markdown PRISMA diagram."""
    duplicates = stats.records_identified - stats.records_after_dedup

    # Use source field for display, fallback to databases list
    source_label = stats.source if stats.source else ', '.join(stats.databases)

    # Build prefilter reasons string
    prefilter_detail = ""
    if stats.prefilter_reasons:
        prefilter_detail = "\n".join(
            f"    - {reason}: {count}"
            for reason, count in stats.prefilter_reasons.items()
        )

    # Build LLM exclusion reasons string
    llm_detail = ""
    if stats.llm_exclusion_reasons:
        llm_detail = "\n".join(
            f"    - {reason}: {count}"
            for reason, count in stats.llm_exclusion_reasons.items()
        )

    md = f"""# {title}

## Identification

| Stage | Count |
|-------|-------|
| Records identified from {source_label} | **{stats.records_identified:,}** |
| Duplicate records removed | {duplicates:,} |
| **Records after deduplication** | **{stats.records_after_dedup:,}** |

## Screening

| Stage | Count |
|-------|-------|
| Records screened | **{stats.records_screened:,}** |
| Pre-filter excluded (rule-based) | {stats.records_excluded_prefilter:,} |
| Records for LLM screening | {stats.records_for_llm_screen:,} |
| LLM screening excluded | {stats.records_excluded_llm:,} |

{f'''### Pre-filter Exclusion Breakdown
{prefilter_detail}
''' if prefilter_detail else ''}
{f'''### LLM Exclusion Breakdown
{llm_detail}
''' if llm_detail else ''}
## Included

| Stage | Count |
|-------|-------|
| **Studies included in review** | **{stats.records_included:,}** |

---

### Flow Summary

```
Identified: {stats.records_identified:,}
    |
    v  (- {duplicates:,} duplicates)
Screened: {stats.records_screened:,}
    |
    +---> Pre-filter excluded: {stats.records_excluded_prefilter:,}
    |
    v
LLM Screened: {stats.records_for_llm_screen:,}
    |
    +---> LLM excluded: {stats.records_excluded_llm:,}
    |
    v
INCLUDED: {stats.records_included:,}
```

"""
    return md


def _generate_svg_diagram(stats: PRISMAStats, title: str) -> str:
    """Generate SVG PRISMA diagram."""
    duplicates = stats.records_identified - stats.records_after_dedup

    # Use source field for display, fallback to databases list
    source_label = stats.source if stats.source else ', '.join(stats.databases)

    # SVG dimensions
    width = 800
    height = 700

    svg = f'''<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">
  <style>
    .title {{ font: bold 20px sans-serif; fill: #333; }}
    .section {{ font: bold 14px sans-serif; fill: #666; }}
    .box {{ fill: #f8f9fa; stroke: #dee2e6; stroke-width: 2; rx: 8; }}
    .box-highlight {{ fill: #e7f5ff; stroke: #339af0; stroke-width: 2; rx: 8; }}
    .text {{ font: 12px sans-serif; fill: #333; }}
    .count {{ font: bold 14px sans-serif; fill: #1971c2; }}
    .arrow {{ stroke: #adb5bd; stroke-width: 2; fill: none; marker-end: url(#arrowhead); }}
    .arrow-exclude {{ stroke: #fa5252; stroke-width: 2; fill: none; marker-end: url(#arrowhead-red); }}
  </style>

  <defs>
    <marker id="arrowhead" markerWidth="10" markerHeight="7" refX="9" refY="3.5" orient="auto">
      <polygon points="0 0, 10 3.5, 0 7" fill="#adb5bd"/>
    </marker>
    <marker id="arrowhead-red" markerWidth="10" markerHeight="7" refX="9" refY="3.5" orient="auto">
      <polygon points="0 0, 10 3.5, 0 7" fill="#fa5252"/>
    </marker>
  </defs>

  <!-- Title -->
  <text x="{width/2}" y="30" text-anchor="middle" class="title">{title}</text>

  <!-- IDENTIFICATION Section -->
  <text x="60" y="70" class="section">IDENTIFICATION</text>

  <!-- Records identified box -->
  <rect x="200" y="80" width="400" height="60" class="box"/>
  <text x="400" y="105" text-anchor="middle" class="text">Records identified from {source_label}</text>
  <text x="400" y="125" text-anchor="middle" class="count">n = {stats.records_identified:,}</text>

  <!-- Arrow down -->
  <path d="M 400 140 L 400 170" class="arrow"/>

  <!-- Duplicates removed box -->
  <rect x="200" y="170" width="400" height="50" class="box"/>
  <text x="400" y="195" text-anchor="middle" class="text">Duplicates removed: {duplicates:,}</text>

  <!-- Arrow down -->
  <path d="M 400 220 L 400 250" class="arrow"/>

  <!-- SCREENING Section -->
  <text x="60" y="270" class="section">SCREENING</text>

  <!-- Records screened box -->
  <rect x="200" y="280" width="400" height="60" class="box"/>
  <text x="400" y="305" text-anchor="middle" class="text">Records screened (title/abstract)</text>
  <text x="400" y="325" text-anchor="middle" class="count">n = {stats.records_screened:,}</text>

  <!-- Arrow down and right (to prefilter excluded) -->
  <path d="M 400 340 L 400 380" class="arrow"/>
  <path d="M 600 310 L 700 310" class="arrow-exclude"/>

  <!-- Prefilter excluded box -->
  <rect x="680" y="280" width="100" height="60" class="box" style="fill: #fff5f5; stroke: #fa5252;"/>
  <text x="730" y="305" text-anchor="middle" class="text" style="font-size: 10px;">Pre-filter</text>
  <text x="730" y="320" text-anchor="middle" class="text" style="font-size: 10px;">excluded</text>
  <text x="730" y="335" text-anchor="middle" class="count" style="font-size: 11px;">n = {stats.records_excluded_prefilter:,}</text>

  <!-- LLM screening box -->
  <rect x="200" y="380" width="400" height="60" class="box"/>
  <text x="400" y="405" text-anchor="middle" class="text">LLM Screening</text>
  <text x="400" y="425" text-anchor="middle" class="count">n = {stats.records_for_llm_screen:,}</text>

  <!-- Arrow down and right (to LLM excluded) -->
  <path d="M 400 440 L 400 480" class="arrow"/>
  <path d="M 600 410 L 700 410" class="arrow-exclude"/>

  <!-- LLM excluded box -->
  <rect x="680" y="380" width="100" height="60" class="box" style="fill: #fff5f5; stroke: #fa5252;"/>
  <text x="730" y="405" text-anchor="middle" class="text" style="font-size: 10px;">LLM</text>
  <text x="730" y="420" text-anchor="middle" class="text" style="font-size: 10px;">excluded</text>
  <text x="730" y="435" text-anchor="middle" class="count" style="font-size: 11px;">n = {stats.records_excluded_llm:,}</text>

  <!-- INCLUDED Section -->
  <text x="60" y="500" class="section">INCLUDED</text>

  <!-- Studies included box -->
  <rect x="200" y="510" width="400" height="70" class="box-highlight"/>
  <text x="400" y="540" text-anchor="middle" class="text">Studies included in systematic review</text>
  <text x="400" y="565" text-anchor="middle" class="count" style="font-size: 18px;">n = {stats.records_included:,}</text>

  <!-- Footer -->
  <text x="{width/2}" y="{height-20}" text-anchor="middle" class="text" style="fill: #868e96; font-size: 10px;">
    Generated by Literature Review Pipeline - PRISMA 2020
  </text>
</svg>'''

    return svg


def save_prisma_diagram(
    stats: PRISMAStats,
    output_path: str,
    format: str | None = None,
    title: str = "PRISMA 2020 Flow Diagram",
) -> str:
    """
    Generate and save a PRISMA diagram to file.

    Args:
        stats: PRISMAStats object
        output_path: Path to save the diagram
        format: Output format. If None, inferred from file extension.
        title: Title for the diagram

    Returns:
        Path to saved file
    """
    # Infer format from extension if not specified
    if format is None:
        if output_path.endswith(".svg"):
            format = "svg"
        elif output_path.endswith(".md"):
            format = "markdown"
        else:
            format = "text"

    diagram = generate_prisma_diagram(stats, format=format, title=title)

    with open(output_path, "w") as f:
        f.write(diagram)

    return output_path


def transform(
    stats_list: list[dict[str, Any]],
    *,
    format: str = "markdown",
    title: str = "PRISMA 2020 Flow Diagram",
) -> list[dict[str, Any]]:
    """
    DocETL-compatible transform function for PRISMA generation.

    Args:
        stats_list: List containing a single stats dictionary
        format: Output format
        title: Diagram title

    Returns:
        List with single dict containing the diagram
    """
    if not stats_list:
        return [{"prisma_diagram": "", "error": "No statistics provided"}]

    stats_dict = stats_list[0]
    prisma_stats = PRISMAStats.from_pipeline_stats(stats_dict)
    diagram = generate_prisma_diagram(prisma_stats, format=format, title=title)

    return [{"prisma_diagram": diagram, "prisma_stats": prisma_stats.__dict__}]
