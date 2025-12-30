"""Pipeline orchestration for the Literature Review system.

This package provides the hybrid pipeline runner that combines:
- Custom Python modules for PubMed API and rule-based processing
- DocETL pipeline for LLM-powered screening and extraction
"""

from ops.pipeline.runner import run_literature_review

__all__ = ["run_literature_review"]
