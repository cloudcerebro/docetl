#!/usr/bin/env python3
"""Generate PDF from the project status update markdown."""

import markdown
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_CENTER
import re


def md_to_pdf(md_file: str, pdf_file: str):
    """Convert markdown to PDF using reportlab."""

    # Read markdown content
    with open(md_file, 'r') as f:
        md_content = f.read()

    # Create PDF document
    doc = SimpleDocTemplate(
        pdf_file,
        pagesize=letter,
        rightMargin=0.75*inch,
        leftMargin=0.75*inch,
        topMargin=0.75*inch,
        bottomMargin=0.75*inch
    )

    # Define styles
    styles = getSampleStyleSheet()

    # Custom styles
    styles.add(ParagraphStyle(
        name='CustomTitle',
        parent=styles['Title'],
        fontSize=18,
        spaceAfter=12,
        textColor=colors.HexColor('#1a1a2e'),
    ))

    styles.add(ParagraphStyle(
        name='CustomH1',
        parent=styles['Heading1'],
        fontSize=16,
        spaceAfter=10,
        spaceBefore=16,
        textColor=colors.HexColor('#16213e'),
    ))

    styles.add(ParagraphStyle(
        name='CustomH2',
        parent=styles['Heading2'],
        fontSize=14,
        spaceAfter=8,
        spaceBefore=12,
        textColor=colors.HexColor('#0f3460'),
    ))

    styles.add(ParagraphStyle(
        name='CustomH3',
        parent=styles['Heading3'],
        fontSize=12,
        spaceAfter=6,
        spaceBefore=10,
        textColor=colors.HexColor('#e94560'),
    ))

    styles.add(ParagraphStyle(
        name='CustomBody',
        parent=styles['Normal'],
        fontSize=10,
        spaceAfter=6,
        leading=14,
    ))

    styles.add(ParagraphStyle(
        name='CustomCode',
        parent=styles['Normal'],
        fontName='Courier',
        fontSize=8,
        spaceAfter=6,
        leftIndent=20,
        backColor=colors.HexColor('#f5f5f5'),
    ))

    styles.add(ParagraphStyle(
        name='TableCell',
        parent=styles['Normal'],
        fontSize=9,
    ))

    # Parse markdown and build story
    story = []
    lines = md_content.split('\n')

    i = 0
    in_code_block = False
    code_content = []
    in_table = False
    table_rows = []

    while i < len(lines):
        line = lines[i]

        # Handle code blocks
        if line.startswith('```'):
            if in_code_block:
                # End code block
                code_text = '\n'.join(code_content)
                story.append(Paragraph(code_text.replace('\n', '<br/>').replace(' ', '&nbsp;'), styles['CustomCode']))
                story.append(Spacer(1, 6))
                code_content = []
                in_code_block = False
            else:
                in_code_block = True
            i += 1
            continue

        if in_code_block:
            code_content.append(line)
            i += 1
            continue

        # Handle tables
        if '|' in line and line.strip().startswith('|'):
            if not in_table:
                in_table = True
                table_rows = []

            # Parse table row
            cells = [c.strip() for c in line.split('|')[1:-1]]

            # Skip separator rows
            if not all(set(c) <= {'-', ':', ' '} for c in cells):
                table_rows.append(cells)

            i += 1
            continue
        elif in_table:
            # End of table
            if table_rows:
                # Create table
                col_count = len(table_rows[0]) if table_rows else 0
                col_width = (7 * inch) / col_count if col_count > 0 else inch

                # Convert to paragraphs
                table_data = []
                for row in table_rows:
                    table_data.append([Paragraph(cell.replace('**', ''), styles['TableCell']) for cell in row])

                if table_data:
                    t = Table(table_data, colWidths=[col_width] * col_count)
                    t.setStyle(TableStyle([
                        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e7f5ff')),
                        ('TEXTCOLOR', (0, 0), (-1, 0), colors.HexColor('#1971c2')),
                        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                        ('FONTSIZE', (0, 0), (-1, -1), 9),
                        ('BOTTOMPADDING', (0, 0), (-1, 0), 8),
                        ('TOPPADDING', (0, 0), (-1, -1), 6),
                        ('BOTTOMPADDING', (0, 1), (-1, -1), 6),
                        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#dee2e6')),
                        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                    ]))
                    story.append(t)
                    story.append(Spacer(1, 10))

            in_table = False
            table_rows = []

        # Handle headers
        if line.startswith('# '):
            story.append(Paragraph(line[2:], styles['CustomTitle']))
            i += 1
            continue
        elif line.startswith('## '):
            story.append(Paragraph(line[3:], styles['CustomH1']))
            i += 1
            continue
        elif line.startswith('### '):
            story.append(Paragraph(line[4:], styles['CustomH2']))
            i += 1
            continue
        elif line.startswith('#### '):
            story.append(Paragraph(line[5:], styles['CustomH3']))
            i += 1
            continue

        # Handle horizontal rules
        if line.strip() == '---':
            story.append(Spacer(1, 10))
            i += 1
            continue

        # Handle empty lines
        if not line.strip():
            story.append(Spacer(1, 6))
            i += 1
            continue

        # Handle regular paragraphs
        # Clean up markdown formatting
        text = line
        text = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', text)  # Bold
        text = re.sub(r'\*(.+?)\*', r'<i>\1</i>', text)  # Italic
        text = re.sub(r'`(.+?)`', r'<font face="Courier" size="8">\1</font>', text)  # Inline code
        text = re.sub(r'\[(.+?)\]\(.+?\)', r'\1', text)  # Links (remove URL)

        # Handle list items
        if text.strip().startswith('- '):
            text = '• ' + text.strip()[2:]
        elif text.strip().startswith('* '):
            text = '• ' + text.strip()[2:]
        elif re.match(r'^\d+\. ', text.strip()):
            pass  # Keep numbered lists as-is

        story.append(Paragraph(text, styles['CustomBody']))
        i += 1

    # Build PDF
    doc.build(story)
    print(f"PDF generated: {pdf_file}")


if __name__ == "__main__":
    md_to_pdf(
        "literature_review_project_status_update.md",
        "literature_review_project_status_update.pdf"
    )
