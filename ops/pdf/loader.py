"""PDF document loading and text extraction.

This module loads PDF files from local paths or directories and converts them
to the document format expected by the literature review pipeline.

Document format (matches PubMed fetch output):
{
    "pmid": str,            # Generated ID: pdf_<hash>
    "title": str,           # Extracted from PDF metadata or filename
    "abstract": str,        # Full text content (or truncated if too long)
    "journal": str,         # Empty for PDFs
    "year": int,            # Extracted from metadata or 0
    "mesh_terms": [],       # Empty for PDFs (no MeSH)
    "topic": str,           # User-provided topic/category
    "source": "pdf",        # Source identifier
    "file_path": str,       # Original file path
}
"""

import hashlib
import os
from pathlib import Path
from typing import Any

from ops.common.logging import get_logger
from ops.pdf.metadata import extract_pdf_metadata

logger = get_logger(__name__)

# Maximum text length (in characters) before truncation
# ~16K tokens ~ 64K characters at ~4 chars/token
MAX_TEXT_CHARS = 64000

# Supported file extensions
SUPPORTED_EXTENSIONS = {".pdf"}


def transform(
    pdf_sources: list[dict[str, Any]],
    *,
    use_ocr: bool = False,
) -> list[dict[str, Any]]:
    """
    Load PDF documents from configured sources.

    This is the DocETL-compatible transform function for PDF loading.

    Args:
        pdf_sources: List of PDF source configurations, each containing:
            - paths: list[str] - File paths or directory paths
            - topic: str - Topic label for these documents
            - recursive: bool - Whether to search subdirectories
        use_ocr: Use OCR for scanned PDFs (requires paddleocr)

    Returns:
        List of document objects ready for pipeline processing
    """
    documents = []

    for source in pdf_sources:
        paths = source.get("paths", [])
        topic = source.get("topic", "uploaded_pdfs")
        recursive = source.get("recursive", False)

        # Collect all PDF files from paths
        pdf_files = _collect_pdf_files(paths, recursive=recursive)

        logger.info(f"Found {len(pdf_files)} PDF files for topic '{topic}'")

        # Load each PDF
        for pdf_path in pdf_files:
            try:
                doc = load_single_pdf(
                    pdf_path,
                    topic=topic,
                    use_ocr=use_ocr,
                )
                documents.append(doc)
            except Exception as e:
                logger.error(f"Failed to load PDF {pdf_path}: {e}")
                # Add error document to preserve audit trail
                documents.append({
                    "pmid": generate_pdf_document_id(pdf_path),
                    "title": os.path.basename(pdf_path),
                    "abstract": "",
                    "journal": "",
                    "year": 0,
                    "mesh_terms": [],
                    "topic": topic,
                    "source": "pdf",
                    "file_path": pdf_path,
                    "error": str(e),
                })

    logger.info(f"Loaded {len(documents)} PDF documents total")
    return documents


def load_single_pdf(
    file_path: str,
    topic: str = "uploaded_pdfs",
    use_ocr: bool = False,
) -> dict[str, Any]:
    """
    Load a single PDF file and convert to pipeline document format.

    Args:
        file_path: Path to the PDF file
        topic: Topic label for the document
        use_ocr: Use OCR for scanned PDFs

    Returns:
        Document dictionary in pipeline format
    """
    # Extract text using appropriate method
    full_text = _extract_pdf_text(file_path, use_ocr=use_ocr)

    # Extract metadata
    metadata = extract_pdf_metadata(file_path)

    # Prepare text (truncate if needed)
    processed_text, was_truncated = _prepare_text_for_pipeline(full_text)

    # Generate document ID
    doc_id = generate_pdf_document_id(file_path)

    if was_truncated:
        logger.debug(f"Truncated text for {os.path.basename(file_path)}")

    # Build document
    return {
        "pmid": doc_id,  # Use generated ID in pmid field for compatibility
        "title": metadata.get("title", os.path.basename(file_path)),
        "abstract": processed_text,  # Full text goes in abstract field
        "journal": metadata.get("journal", ""),
        "year": metadata.get("year", 0),
        "mesh_terms": [],  # PDFs don't have MeSH terms
        "topic": topic,
        "source": "pdf",
        "file_path": file_path,
    }


def generate_pdf_document_id(file_path: str) -> str:
    """
    Generate unique document ID for PDF files.

    Format: pdf_<hash>
    Uses SHA-256 hash of file identity (path + size + mtime).
    """
    abs_path = os.path.abspath(file_path)
    stat = os.stat(abs_path)

    identity = f"{abs_path}:{stat.st_size}:{stat.st_mtime}"
    hash_digest = hashlib.sha256(identity.encode()).hexdigest()[:12]

    return f"pdf_{hash_digest}"


def load_pdf_documents(
    paths: list[str],
    topic: str = "uploaded_pdfs",
    recursive: bool = False,
    **kwargs,
) -> list[dict[str, Any]]:
    """
    Convenience function to load PDFs from paths.

    This is a simpler interface than transform() for programmatic use.

    Args:
        paths: List of file paths or directory paths containing PDFs
        topic: Topic label for grouping these documents
        recursive: Whether to search subdirectories for PDFs
        **kwargs: Additional arguments passed to transform()

    Returns:
        List of document dictionaries in pipeline format
    """
    sources = [{"paths": paths, "topic": topic, "recursive": recursive}]
    return transform(sources, **kwargs)


def _collect_pdf_files(paths: list[str], recursive: bool = False) -> list[str]:
    """Collect all PDF file paths from a list of paths/directories."""
    pdf_files = []

    for path in paths:
        path_obj = Path(path)

        if not path_obj.exists():
            logger.warning(f"Path does not exist: {path}")
            continue

        if path_obj.is_file():
            if path_obj.suffix.lower() in SUPPORTED_EXTENSIONS:
                pdf_files.append(str(path_obj))
            else:
                logger.warning(f"Unsupported file type: {path}")
        elif path_obj.is_dir():
            pattern = "**/*.pdf" if recursive else "*.pdf"
            for pdf_path in path_obj.glob(pattern):
                pdf_files.append(str(pdf_path))

    return sorted(pdf_files)


def _extract_pdf_text(file_path: str, use_ocr: bool = False) -> str:
    """Extract text from PDF using PyMuPDF or OCR."""
    if use_ocr:
        try:
            from docetl.parsing_tools import paddleocr_pdf_to_string

            result = paddleocr_pdf_to_string({"text": file_path})
            return result[0]["text"] if result else ""
        except ImportError:
            logger.warning("PaddleOCR not available, falling back to PyMuPDF")

    # Default: Use PyMuPDF (fast, handles most PDFs)
    try:
        import fitz  # pymupdf
    except ImportError:
        raise ImportError(
            "PyMuPDF (fitz) is required for PDF text extraction. "
            "Install with: pip install pymupdf"
        )

    text_parts = []
    with fitz.open(file_path) as doc:
        for page in doc:
            text_parts.append(page.get_text())

    return "\n\n".join(text_parts)


def _prepare_text_for_pipeline(full_text: str) -> tuple[str, bool]:
    """
    Prepare PDF text for the abstract field, truncating if needed.

    Args:
        full_text: Full extracted text from PDF

    Returns:
        Tuple of (processed_text, was_truncated)
    """
    if len(full_text) <= MAX_TEXT_CHARS:
        return full_text, False

    # Intelligent truncation: keep beginning and end
    half = MAX_TEXT_CHARS // 2
    truncated = (
        full_text[:half]
        + "\n\n[... content truncated due to length ...]\n\n"
        + full_text[-half:]
    )

    return truncated, True
