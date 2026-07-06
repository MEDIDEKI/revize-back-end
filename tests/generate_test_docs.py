"""Generate sample PDF and DOCX for extract tests."""
import os
from pypdf import PdfWriter
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import LETTER
from docx import Document

DIR = os.path.dirname(__file__)
PDF = os.path.join(DIR, "sample.pdf")
DOCX = os.path.join(DIR, "sample.docx")

TEXT_LINES = [
    "Mitochondria Notes",
    "Mitochondria are the powerhouse of the cell.",
    "They generate ATP through oxidative phosphorylation.",
    "They have a double membrane structure.",
    "Contain their own circular DNA (mtDNA).",
]

def build_pdf():
    c = canvas.Canvas(PDF, pagesize=LETTER)
    y = 720
    for line in TEXT_LINES:
        c.drawString(72, y, line)
        y -= 24
    c.showPage()
    c.save()
    return PDF

def build_docx():
    doc = Document()
    doc.add_heading(TEXT_LINES[0], level=1)
    for line in TEXT_LINES[1:]:
        doc.add_paragraph(line)
    doc.save(DOCX)
    return DOCX

if __name__ == "__main__":
    print(build_pdf())
    print(build_docx())
