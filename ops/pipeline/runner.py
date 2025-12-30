"""Hybrid pipeline runner combining custom modules with DocETL.

This module orchestrates the complete literature review pipeline:
- Stages 1-4a: Custom Python code (PubMed API, rule-based screening)
- Stages 4b-5: DocETL pipeline (LLM screening and extraction)
- Stages 6-7: Custom Python code (reporting, email)

The hybrid approach leverages DocETL's strengths (LLM caching, retries,
cost tracking, validation) while keeping custom logic for non-LLM stages.
"""

import os
from datetime import datetime
from typing import Any

from docetl.api import (
    Dataset,
    FilterOp,
    MapOp,
    Pipeline,
    PipelineOutput,
    PipelineStep,
)

from ops.common.checkpoint import PipelineCheckpoint, get_config_hash
from ops.common.config import PipelineConfig, load_config
from ops.common.dedup import deduplicate_by_pmid
from ops.common.logging import get_logger
from ops.extract.screen import conservative_prefilter
from ops.notify.send_email import transform as send_email
from ops.pdf.loader import transform as load_pdfs
from ops.pubmed.fetch import transform as fetch_abstracts
from ops.pubmed.query_builder import transform as build_queries
from ops.pubmed.search import transform as search_pubmed
from ops.report.prisma import PRISMAStats, generate_prisma_diagram, save_prisma_diagram
from ops.report.render_markdown import transform as render_report

logger = get_logger(__name__)


# =============================================================================
# DocETL Prompts for LLM Stages
# =============================================================================

def get_screening_prompt(inclusion_criteria: list[str], exclusion_criteria: list[str]) -> str:
    """Generate the LLM screening prompt with criteria."""
    inclusion_list = "\n".join(f"- {c}" for c in inclusion_criteria)
    exclusion_list = "\n".join(f"- {c}" for c in exclusion_criteria) if exclusion_criteria else "- None specified"

    return f"""Evaluate this research paper for inclusion in a systematic literature review.

TITLE: {{{{ input.title }}}}

ABSTRACT:
{{{{ input.abstract }}}}

{{% if input.mesh_terms %}}
SUPPLEMENTARY CONTEXT - MeSH Terms:
{{% for term in input.mesh_terms %}}
- {{{{ term.descriptor }}}}{{% if term.major_topic %}} (Major){{% endif %}}
{{% endfor %}}
{{% endif %}}

INCLUSION CRITERIA (at least one must be met to include):
{inclusion_list}

EXCLUSION CRITERIA (if ANY are met, exclude the paper):
{exclusion_list}

RULES:
1. Evaluate ONLY based on information in the title and abstract
2. NEVER hallucinate or infer information not explicitly stated
3. When uncertain, ERR ON THE SIDE OF INCLUSION
4. Use MeSH terms as supplementary confirmation only

For each criterion, note whether it is met and provide verbatim evidence from the abstract."""


EXTRACTION_PROMPT = """Extract structured research information from this paper.

TITLE: {{ input.title }}

ABSTRACT:
{{ input.abstract }}

Extract the following PICO fields. For each field:
- Extract the information ONLY if explicitly stated in the abstract
- Provide the EXACT verbatim quote as evidence
- Note which section the evidence came from (Background, Methods, Results, Conclusions)
- If information is not stated, use null

Fields to extract:
1. POPULATION: Who was studied? (sample size, patient characteristics, inclusion criteria)
2. INTERVENTION: What treatment/intervention was tested?
3. STUDY_DESIGN: What type of study? (RCT, cohort, meta-analysis, etc.)
4. OUTCOMES: What were the primary outcomes measured and results?

Remember: Never hallucinate. Only extract what is explicitly stated."""


FILTER_PROMPT = """Based on the screening evaluation, should this document be included?

Screening Decision: {{ input.screening_decision }}
Screening Confidence: {{ input.screening_confidence }}
Summary: {{ input.screening_summary }}

Rules:
1. If screening_decision is true, INCLUDE the document
2. If screening_decision is false AND confidence >= 0.6, EXCLUDE
3. If screening_decision is false BUT confidence < 0.6, INCLUDE (uncertain case)

Should this document be included in the systematic review?"""


# =============================================================================
# Main Pipeline Runner
# =============================================================================

def run_literature_review(
    config_path: str | None = None,
    config: PipelineConfig | None = None,
    *,
    skip_email: bool = False,
    output_dir: str = "./output",
    verbose: bool = True,
    resume: bool = False,
    run_id: str | None = None,
) -> dict[str, Any]:
    """
    Run the complete literature review pipeline.

    Args:
        config_path: Path to YAML/JSON configuration file.
        config: Pre-loaded PipelineConfig object (alternative to config_path).
        skip_email: If True, skip email notification stage.
        output_dir: Directory for output files.
        verbose: If True, print progress information.
        resume: If True, attempt to resume from last checkpoint.
        run_id: Specific run ID to use/resume. If None, auto-generated.

    Returns:
        Dictionary with pipeline results:
        - extracted_data: List of extracted paper data
        - report_path: Path to generated markdown report
        - statistics: Pipeline statistics (counts, costs, etc.)
        - checkpoint_status: Checkpoint information
    """
    # Load configuration
    if config is None:
        if config_path is None:
            raise ValueError("Either config_path or config must be provided")
        config = load_config(config_path)

    # Initialize checkpointing
    config_hash = get_config_hash(config)
    checkpoint = PipelineCheckpoint(
        output_dir=output_dir,
        run_id=run_id,
        config_hash=config_hash,
    )

    # Check for resume
    resume_stage = None
    resume_data = {}
    if resume:
        last_stage, last_data = checkpoint.get_resume_point()
        if last_stage:
            resume_stage = last_stage
            resume_data = last_data or {}
            if verbose:
                logger.info(f"Resuming from checkpoint: {last_stage}")
                logger.info(f"Completed stages: {checkpoint.metadata['completed_stages']}")
        else:
            if verbose:
                logger.info("No checkpoint found, starting fresh")

    # Determine input source mode
    is_pdf_mode = getattr(config, "source", "pubmed") == "pdf"

    if verbose:
        logger.info("Starting literature review pipeline")
        if is_pdf_mode:
            logger.info("Mode: PDF input")
            logger.info(f"PDF paths: {config.pdf_input.paths}")
        else:
            logger.info("Mode: PubMed search")
            logger.info(f"Topics: {len(config.topics)}")
        logger.info(f"Run ID: {checkpoint.run_id}")

    # Initialize statistics
    stats = {
        "start_time": datetime.now().isoformat(),
        "source": "pdf" if is_pdf_mode else "pubmed",
        "topics": 0 if is_pdf_mode else len(config.topics),
        "searched": 0,
        "fetched": 0,
        "pdf_loaded": 0,
        "duplicates_removed": 0,
        "unique_papers": 0,
        "prefilter_excluded": 0,
        "llm_screened": 0,
        "included": 0,
        "extracted": 0,
        "llm_cost": 0.0,
    }

    # Helper to check if we should skip a stage (already completed in resume)
    def should_skip(stage: str) -> bool:
        if not resume:
            return False
        return checkpoint.is_stage_complete(stage)

    # =========================================================================
    # INPUT STAGE: Either PubMed (stages 1-3) or PDF loading
    # =========================================================================
    if is_pdf_mode:
        # ---------------------------------------------------------------------
        # PDF MODE: Load documents from local PDF files
        # ---------------------------------------------------------------------
        if should_skip("pdf_load"):
            pdf_data = checkpoint.load_stage("pdf_load")
            documents = pdf_data.get("documents", [])
            stats["pdf_loaded"] = len(documents)
            stats["fetched"] = len(documents)
            if verbose:
                logger.info(f"Stage PDF: Loaded {len(documents)} documents from checkpoint")
        else:
            if verbose:
                logger.info("Stage PDF: Loading PDF documents...")

            pdf_config = config.pdf_input
            documents = load_pdfs([{
                "paths": pdf_config.paths,
                "topic": pdf_config.topic,
                "recursive": pdf_config.recursive,
            }])

            stats["pdf_loaded"] = len(documents)
            stats["fetched"] = len(documents)
            checkpoint.save_stage("pdf_load", {"documents": documents}, stats)

            if verbose:
                logger.info(f"Loaded {len(documents)} PDF documents")

    else:
        # ---------------------------------------------------------------------
        # PUBMED MODE: Stages 1-3 (Query, Search, Fetch)
        # ---------------------------------------------------------------------

        # STAGE 1: Build Queries
        if should_skip("queries"):
            queries = checkpoint.load_stage("queries").get("queries", [])
            if verbose:
                logger.info(f"Stage 1: Loaded {len(queries)} queries from checkpoint")
        else:
            if verbose:
                logger.info("Stage 1: Building PubMed queries...")

            topics_input = [
                {
                    "name": topic.name,
                    "include_terms": topic.include_terms,
                    "exclude_terms": topic.exclude_terms,
                    "mesh_terms": topic.mesh_terms,
                    "max_results": topic.max_results,
                    "start_year": topic.start_year or config.search.date_range.get("from") if config.search.date_range else None,
                    "end_year": topic.end_year or config.search.date_range.get("to") if config.search.date_range else None,
                }
                for topic in config.topics
            ]

            queries = build_queries(topics_input)
            checkpoint.save_stage("queries", {"queries": queries})

            if verbose:
                logger.info(f"Built {len(queries)} queries")

        # STAGE 2: Search PubMed
        if should_skip("search"):
            search_results = checkpoint.load_stage("search").get("search_results", [])
            stats["searched"] = sum(len(r.get("pmids", [])) for r in search_results)
            if verbose:
                logger.info(f"Stage 2: Loaded {stats['searched']} PMIDs from checkpoint")
        else:
            if verbose:
                logger.info("Stage 2: Searching PubMed...")

            search_results = search_pubmed(queries)
            stats["searched"] = sum(len(r.get("pmids", [])) for r in search_results)
            checkpoint.save_stage("search", {"search_results": search_results}, stats)

            if verbose:
                logger.info(f"Found {stats['searched']} total PMIDs")

        # STAGE 3: Fetch Abstracts
        if should_skip("fetch"):
            documents = checkpoint.load_stage("fetch").get("documents", [])
            stats["fetched"] = len(documents)
            if verbose:
                logger.info(f"Stage 3: Loaded {stats['fetched']} documents from checkpoint")
        else:
            if verbose:
                logger.info("Stage 3: Fetching abstracts...")

            documents = fetch_abstracts(search_results)
            stats["fetched"] = len(documents)
            checkpoint.save_stage("fetch", {"documents": documents}, stats)

            if verbose:
                logger.info(f"Fetched {stats['fetched']} documents")

    # =========================================================================
    # STAGE 3b: Deduplicate by PMID (works for both modes)
    # =========================================================================
    if should_skip("dedup"):
        dedup_data = checkpoint.load_stage("dedup")
        documents = dedup_data.get("documents", [])
        dedup_stats = dedup_data.get("dedup_stats", {})
        stats["duplicates_removed"] = dedup_stats.get("duplicates_removed", 0)
        stats["unique_papers"] = dedup_stats.get("unique_pmids", len(documents))
        if verbose:
            logger.info(f"Stage 3b: Loaded {len(documents)} deduplicated documents from checkpoint")
    else:
        if verbose:
            logger.info("Stage 3b: Deduplicating documents by PMID...")

        documents, dedup_stats = deduplicate_by_pmid(documents)
        stats["duplicates_removed"] = dedup_stats["duplicates_removed"]
        stats["unique_papers"] = dedup_stats["unique_pmids"]
        checkpoint.save_stage("dedup", {"documents": documents, "dedup_stats": dedup_stats}, stats)

        if verbose:
            if dedup_stats["duplicates_removed"] > 0:
                logger.info(
                    f"Deduplicated: {dedup_stats['total_input']} → {dedup_stats['unique_pmids']} "
                    f"({dedup_stats['duplicates_removed']} duplicates removed)"
                )
            else:
                logger.info("No duplicates found")

    # =========================================================================
    # STAGE 4a: Rule-Based Pre-Filter
    # =========================================================================
    if should_skip("prefilter"):
        prefilter_data = checkpoint.load_stage("prefilter")
        excluded_docs = prefilter_data.get("excluded_docs", [])
        docs_for_llm = prefilter_data.get("docs_for_llm", [])
        stats["prefilter_excluded"] = len(excluded_docs)
        if verbose:
            logger.info(f"Stage 4a: Loaded prefilter results from checkpoint ({len(docs_for_llm)} for LLM)")
    else:
        if verbose:
            logger.info("Stage 4a: Applying conservative pre-filter...")

        excluded_docs, docs_for_llm = conservative_prefilter(documents)
        stats["prefilter_excluded"] = len(excluded_docs)
        checkpoint.save_stage("prefilter", {"excluded_docs": excluded_docs, "docs_for_llm": docs_for_llm}, stats)

        if verbose:
            logger.info(f"Pre-filter excluded {len(excluded_docs)} documents")
            logger.info(f"Sending {len(docs_for_llm)} documents to LLM screening")

        # Save excluded documents for audit
        _save_audit_trail(excluded_docs, output_dir, "prefilter_excluded.json")

    # =========================================================================
    # STAGES 4b-5: DocETL Pipeline (LLM Screening + Extraction)
    # =========================================================================
    if should_skip("extract"):
        extract_data = checkpoint.load_stage("extract")
        docetl_result = extract_data.get("docetl_result", [])
        stats["llm_screened"] = extract_data.get("llm_screened", 0)
        stats["included"] = len(docetl_result)
        stats["extracted"] = len(docetl_result)
        stats["llm_cost"] = extract_data.get("llm_cost", 0.0)
        if verbose:
            logger.info(f"Stages 4b-5: Loaded {len(docetl_result)} extracted documents from checkpoint")
    else:
        if verbose:
            logger.info("Stages 4b-5: Running DocETL pipeline for LLM processing...")

        if docs_for_llm:
            # Build inclusion/exclusion criteria from config
            inclusion_criteria = config.screening.inclusion_terms or [
                "Study involves human participants",
                "Study evaluates the intervention of interest",
                "Study reports clinical outcomes",
            ]
            exclusion_criteria = config.screening.exclusion_terms or []

            # Create DocETL pipeline
            docetl_result, llm_cost = _run_docetl_pipeline(
                documents=docs_for_llm,
                inclusion_criteria=inclusion_criteria,
                exclusion_criteria=exclusion_criteria,
                model=config.extraction.model,
                confidence_threshold=config.screening.confidence_threshold,
            )

            stats["llm_screened"] = len(docs_for_llm)
            stats["included"] = len(docetl_result)
            stats["extracted"] = len(docetl_result)
            stats["llm_cost"] = llm_cost
        else:
            docetl_result = []

        # Save checkpoint after LLM processing (most expensive stage)
        checkpoint.save_stage("extract", {
            "docetl_result": docetl_result,
            "llm_screened": stats["llm_screened"],
            "llm_cost": stats["llm_cost"],
        }, stats)

        if verbose:
            logger.info(f"LLM screening included {stats['included']} documents")
            logger.info(f"LLM cost: ${stats['llm_cost']:.4f}")

    # =========================================================================
    # STAGE 6: Generate Report
    # =========================================================================
    if should_skip("report"):
        report_data = checkpoint.load_stage("report")
        report_content = report_data.get("report_content", "")
        report_path = report_data.get("report_path", "")
        if verbose:
            logger.info(f"Stage 6: Report loaded from checkpoint: {report_path}")
    else:
        if verbose:
            logger.info("Stage 6: Generating report...")

        report_result = render_report(docetl_result)
        report_content = report_result[0]["report"] if report_result else "No results to report."

        # Save report
        os.makedirs(output_dir, exist_ok=True)
        report_filename = f"literature_review_{checkpoint.run_id}.md"
        report_path = os.path.join(output_dir, report_filename)

        with open(report_path, "w") as f:
            f.write(report_content)

        checkpoint.save_stage("report", {"report_content": report_content, "report_path": report_path})

        if verbose:
            logger.info(f"Report saved to {report_path}")

    # =========================================================================
    # STAGE 6b: Generate PRISMA Diagram
    # =========================================================================
    prisma_path = None
    if getattr(config.output, "generate_prisma", True):
        if verbose:
            logger.info("Stage 6b: Generating PRISMA flow diagram...")

        # Build PRISMA stats
        # For PDF mode, records_identified is the number of PDFs loaded
        records_identified = stats["pdf_loaded"] if is_pdf_mode else stats["searched"]
        topics_list = [config.pdf_input.topic] if is_pdf_mode else [t.name for t in config.topics]

        prisma_stats = PRISMAStats(
            records_identified=records_identified,
            records_after_dedup=stats["unique_papers"],
            records_screened=stats["unique_papers"],
            records_excluded_prefilter=stats["prefilter_excluded"],
            records_for_llm_screen=stats["llm_screened"],
            records_excluded_llm=stats["llm_screened"] - stats["included"],
            records_included=stats["included"],
            topics=topics_list,
            source="Uploaded PDFs" if is_pdf_mode else "PubMed",
        )

        # Generate and save in multiple formats
        prisma_base = os.path.join(output_dir, f"prisma_{checkpoint.run_id}")

        # Markdown version
        prisma_md = generate_prisma_diagram(prisma_stats, format="markdown")
        prisma_md_path = f"{prisma_base}.md"
        with open(prisma_md_path, "w") as f:
            f.write(prisma_md)

        # SVG version
        prisma_svg = generate_prisma_diagram(prisma_stats, format="svg")
        prisma_svg_path = f"{prisma_base}.svg"
        with open(prisma_svg_path, "w") as f:
            f.write(prisma_svg)

        # Text version
        prisma_txt = generate_prisma_diagram(prisma_stats, format="text")
        prisma_txt_path = f"{prisma_base}.txt"
        with open(prisma_txt_path, "w") as f:
            f.write(prisma_txt)

        prisma_path = prisma_md_path  # Return the markdown path as primary

        if verbose:
            logger.info(f"PRISMA diagrams saved to {prisma_base}.[md|svg|txt]")

    # =========================================================================
    # STAGE 7: Email Notification (Optional)
    # =========================================================================
    if not skip_email and config.output.email_recipients:
        if should_skip("email"):
            if verbose:
                logger.info("Stage 7: Email already sent (from checkpoint)")
        else:
            if verbose:
                logger.info("Stage 7: Sending email notification...")

            email_result = send_email(
                [{"report": report_content}],
                recipients=config.output.email_recipients,
                subject=f"Literature Review Report - {datetime.now().strftime('%Y-%m-%d')}",
            )

            if verbose:
                if email_result[0].get("success"):
                    logger.info("Email sent successfully")
                else:
                    logger.warning(f"Email failed: {email_result[0].get('error')}")

            checkpoint.save_stage("email", {"sent": email_result[0].get("success", False)})

    # =========================================================================
    # Finalize Statistics
    # =========================================================================
    stats["end_time"] = datetime.now().isoformat()
    stats["run_id"] = checkpoint.run_id

    # Save statistics
    _save_audit_trail(stats, output_dir, "pipeline_stats.json")

    if verbose:
        logger.info("Pipeline complete!")
        logger.info(f"  Run ID: {checkpoint.run_id}")
        logger.info(f"  Source: {stats['source']}")
        if is_pdf_mode:
            logger.info(f"  PDFs loaded: {stats['pdf_loaded']}")
        else:
            logger.info(f"  Searched: {stats['searched']}")
            logger.info(f"  Fetched: {stats['fetched']}")
        logger.info(f"  Duplicates removed: {stats['duplicates_removed']}")
        logger.info(f"  Pre-filter excluded: {stats['prefilter_excluded']}")
        logger.info(f"  LLM screened: {stats['llm_screened']}")
        logger.info(f"  Final included: {stats['included']}")
        logger.info(f"  Total LLM cost: ${stats['llm_cost']:.4f}")

    return {
        "extracted_data": docetl_result,
        "report_path": report_path,
        "prisma_path": prisma_path,
        "statistics": stats,
        "checkpoint_status": checkpoint.get_status(),
    }


def _run_docetl_pipeline(
    documents: list[dict[str, Any]],
    inclusion_criteria: list[str],
    exclusion_criteria: list[str],
    model: str = "gpt-4o-mini",
    confidence_threshold: float = 0.6,
) -> tuple[list[dict[str, Any]], float]:
    """
    Run the DocETL pipeline for LLM screening and extraction.

    Returns:
        Tuple of (extracted_results, total_cost)
    """
    # Prepare documents for DocETL (flatten structure if needed)
    prepared_docs = []
    for doc in documents:
        # Handle nested document structure from prefilter
        if "document" in doc:
            flat_doc = {**doc["document"]}
            flat_doc["topic"] = doc.get("topic", "")
            flat_doc["pmid"] = doc.get("pmid", flat_doc.get("pmid", ""))
        else:
            flat_doc = doc
        prepared_docs.append(flat_doc)

    # Build the DocETL pipeline
    pipeline = Pipeline(
        name="llm_literature_processing",
        datasets={
            "documents": Dataset(type="memory", path=prepared_docs)
        },
        operations=[
            # Stage 4b: LLM Screening (Map)
            MapOp(
                name="llm_screen",
                type="map",
                prompt=get_screening_prompt(inclusion_criteria, exclusion_criteria),
                output={
                    "schema": {
                        "screening_decision": "boolean",
                        "screening_confidence": "float",
                        "screening_summary": "string",
                    }
                },
            ),
            # Stage 4b: Apply Filter
            FilterOp(
                name="apply_screen_filter",
                type="filter",
                prompt=FILTER_PROMPT,
                output={
                    "schema": {
                        "include": "boolean",
                    }
                },
            ),
            # Stage 5: PICO Extraction
            MapOp(
                name="extract_pico",
                type="map",
                prompt=EXTRACTION_PROMPT,
                output={
                    "schema": {
                        "population": "string",
                        "intervention": "string",
                        "study_design": "string",
                        "outcomes": "string",
                        "population_evidence": "string",
                        "intervention_evidence": "string",
                        "study_design_evidence": "string",
                        "outcomes_evidence": "string",
                    }
                },
            ),
        ],
        steps=[
            PipelineStep(
                name="process_documents",
                input="documents",
                operations=["llm_screen", "apply_screen_filter", "extract_pico"],
            )
        ],
        output=PipelineOutput(type="memory"),
        default_model=model,
    )

    # Run the pipeline
    try:
        result = pipeline.run()

        # Extract cost from pipeline (if available)
        # DocETL tracks costs internally
        total_cost = getattr(pipeline, "_total_cost", 0.0)

        return result, total_cost

    except Exception as e:
        logger.error(f"DocETL pipeline failed: {e}")
        raise


def _save_audit_trail(data: Any, output_dir: str, filename: str) -> None:
    """Save data to audit trail file."""
    import json

    os.makedirs(output_dir, exist_ok=True)
    filepath = os.path.join(output_dir, filename)

    with open(filepath, "w") as f:
        json.dump(data, f, indent=2, default=str)


# =============================================================================
# CLI Entry Point
# =============================================================================

def main():
    """Command-line entry point."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Run the Literature Review Pipeline"
    )
    parser.add_argument(
        "config",
        help="Path to pipeline configuration file (YAML or JSON)",
    )
    parser.add_argument(
        "--output-dir", "-o",
        default="./output",
        help="Output directory for results (default: ./output)",
    )
    parser.add_argument(
        "--skip-email",
        action="store_true",
        help="Skip email notification stage",
    )
    parser.add_argument(
        "--quiet", "-q",
        action="store_true",
        help="Suppress progress output",
    )

    args = parser.parse_args()

    result = run_literature_review(
        config_path=args.config,
        output_dir=args.output_dir,
        skip_email=args.skip_email,
        verbose=not args.quiet,
    )

    print(f"\nPipeline complete!")
    print(f"Report: {result['report_path']}")
    print(f"Included papers: {result['statistics']['included']}")
    print(f"Total cost: ${result['statistics']['llm_cost']:.4f}")


if __name__ == "__main__":
    main()
