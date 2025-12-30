"""PDF metadata extraction.

Extracts title, year, and other metadata from PDF files.
"""

import os
import re
from typing import Any

from ops.common.logging import get_logger

logger = get_logger(__name__)


def extract_pdf_metadata(file_path: str) -> dict[str, Any]:
    """
    Extract metadata from a PDF file.

    Attempts to extract:
    - title: From PDF metadata, first heading, or filename
    - year: From PDF metadata or filename patterns
    - journal: From PDF metadata if available

    Args:
        file_path: Path to the PDF file

    Returns:
        Dictionary with extracted metadata fields
    """
    metadata = {
        "title": "",
        "year": 0,
        "journal": "",
    }

    try:
        import fitz  # pymupdf
    except ImportError:
        logger.warning("PyMuPDF not available, using filename as title")
        metadata["title"] = os.path.splitext(os.path.basename(file_path))[0]
        metadata["year"] = _extract_year_from_filename(file_path)
        return metadata

    try:
        with fitz.open(file_path) as doc:
            # Get PDF metadata
            pdf_metadata = doc.metadata

            # Extract title
            if pdf_metadata.get("title"):
                metadata["title"] = pdf_metadata["title"].strip()
            else:
                # Try to extract from first page
                metadata["title"] = _extract_title_from_content(doc)

            # Extract year from creationDate or modDate
            for date_field in ["creationDate", "modDate"]:
                if pdf_metadata.get(date_field):
                    year = _extract_year_from_date(pdf_metadata[date_field])
                    if year:
                        metadata["year"] = year
                        break

            # Journal from metadata (sometimes in subject or creator)
            if pdf_metadata.get("subject"):
                metadata["journal"] = pdf_metadata["subject"]

    except Exception as e:
        logger.warning(f"Error extracting PDF metadata from {file_path}: {e}")

    # Fallback: use filename as title
    if not metadata["title"]:
        metadata["title"] = os.path.splitext(os.path.basename(file_path))[0]

    # Try to extract year from filename if not found
    if not metadata["year"]:
        metadata["year"] = _extract_year_from_filename(file_path)

    return metadata


def _extract_title_from_content(doc) -> str:
    """
    Extract title from first page content.

    Looks for the largest text on the first page, which is typically the title.
    """
    if len(doc) == 0:
        return ""

    first_page = doc[0]

    try:
        blocks = first_page.get_text("dict")["blocks"]
    except Exception:
        return ""

    # Look for text blocks, find the one that looks like a title
    candidates = []

    for block in blocks:
        if "lines" not in block:
            continue

        for line in block["lines"]:
            if not line.get("spans"):
                continue

            text = " ".join(span.get("text", "") for span in line["spans"])
            text = text.strip()

            # Skip very short or very long lines
            if len(text) < 10 or len(text) > 300:
                continue

            # Skip lines that look like headers/footers
            skip_patterns = [
                "page", "doi:", "http", "www.", "copyright",
                "abstract", "introduction", "references",
            ]
            if any(x in text.lower() for x in skip_patterns):
                continue

            # Get average font size for this line
            sizes = [span.get("size", 0) for span in line["spans"]]
            if sizes:
                avg_size = sum(sizes) / len(sizes)
                candidates.append((text, avg_size))

    if not candidates:
        return ""

    # Return the text with the largest font size (likely the title)
    candidates.sort(key=lambda x: x[1], reverse=True)
    return candidates[0][0]


def _extract_year_from_date(date_str: str) -> int:
    """
    Extract year from PDF date string.

    PDF date format: D:YYYYMMDDHHmmSS or variations
    """
    if not date_str:
        return 0

    # Try standard PDF date format
    match = re.search(r"D:(\d{4})", date_str)
    if match:
        return int(match.group(1))

    # Try plain year
    match = re.search(r"(19|20)\d{2}", date_str)
    if match:
        return int(match.group())

    return 0


def _extract_year_from_filename(file_path: str) -> int:
    """
    Extract year from filename patterns.

    Matches patterns like:
    - paper_2023.pdf
    - 2023_study.pdf
    - Smith2023.pdf
    - (2023).pdf
    """
    filename = os.path.basename(file_path)
    match = re.search(r"(19|20)\d{2}", filename)
    if match:
        return int(match.group())
    return 0
