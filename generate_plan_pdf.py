"""Convert the planning document Markdown to PDF using markdown-pdf."""

from pathlib import Path
from markdown_pdf import MarkdownPdf, Section

# Input and output paths - Updated to use the LLM screening integration plan
PLAN_MD = Path(__file__).parent / "llm_screening_integration_plan.md"
OUTPUT_PDF = Path(__file__).parent / "llm_screening_integration_plan.pdf"

# CSS styling for professional PDF output
CSS_STYLES = """
body {
    font-family: Helvetica, Arial, sans-serif;
    font-size: 11pt;
    line-height: 1.6;
    color: #333;
}

h1 {
    color: #1a365d;
    border-bottom: 3px solid #2c5282;
    padding-bottom: 10px;
    font-size: 22pt;
}

h2 {
    color: #2c5282;
    border-bottom: 1px solid #bee3f8;
    padding-bottom: 5px;
    font-size: 16pt;
    margin-top: 25px;
}

h3 {
    color: #2d3748;
    font-size: 13pt;
    margin-top: 18px;
}

h4 {
    color: #4a5568;
    font-size: 11pt;
    margin-top: 12px;
}

table {
    width: 100%;
    border-collapse: collapse;
    margin: 12px 0;
    font-size: 10pt;
}

th {
    background-color: #2c5282;
    color: white;
    padding: 8px 6px;
    text-align: left;
    font-weight: 600;
}

td {
    padding: 6px;
    border-bottom: 1px solid #e2e8f0;
}

tr:nth-child(even) {
    background-color: #f7fafc;
}

code {
    background-color: #edf2f7;
    padding: 1px 4px;
    border-radius: 3px;
    font-family: Monaco, Courier, monospace;
    font-size: 9pt;
}

pre {
    background-color: #1a202c;
    color: #e2e8f0;
    padding: 12px;
    border-radius: 5px;
    font-size: 9pt;
    line-height: 1.4;
    overflow-wrap: break-word;
    white-space: pre-wrap;
}

pre code {
    background-color: transparent;
    padding: 0;
    color: inherit;
}

blockquote {
    border-left: 4px solid #2c5282;
    margin: 12px 0;
    padding: 8px 15px;
    background-color: #ebf8ff;
}

ul, ol {
    margin: 8px 0;
    padding-left: 20px;
}

li {
    margin: 4px 0;
}

hr {
    border: none;
    border-top: 2px solid #e2e8f0;
    margin: 25px 0;
}

strong {
    color: #1a202c;
}
"""


def convert_markdown_to_pdf():
    """Read markdown file and convert to PDF."""

    # Read the markdown content
    print(f"Reading: {PLAN_MD}")
    md_content = PLAN_MD.read_text(encoding="utf-8")

    # Create PDF with styling
    pdf = MarkdownPdf(toc_level=2)
    pdf.meta["title"] = "Literature Review Pipeline - Planning Document"
    pdf.meta["author"] = "DocETL"

    # Add the content as a section
    pdf.add_section(Section(md_content, toc=False), user_css=CSS_STYLES)

    # Save the PDF
    print(f"Generating PDF: {OUTPUT_PDF}")
    pdf.save(str(OUTPUT_PDF))

    print(f"✅ PDF generated successfully: {OUTPUT_PDF}")
    return OUTPUT_PDF


if __name__ == "__main__":
    convert_markdown_to_pdf()
