"""PDF document loading for literature review pipeline.

This module provides PDF loading capabilities as an alternative to PubMed fetching.
Users can upload their own PDFs and run them through the screening and extraction
stages of the pipeline.

Usage:
    from ops.pdf import load_pdf_documents

    documents = load_pdf_documents(
        paths=["/path/to/papers/"],
        topic="my_research",
    )
"""

from ops.pdf.loader import load_pdf_documents, transform

__all__ = ["load_pdf_documents", "transform"]
