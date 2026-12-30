"""Tests for DocumentTextExtractor. All fixtures are built in code, except the Hebrew PDF."""

import io
import pathlib
import zipfile

import pytest
from pptx import Presentation
from pptx.util import Inches
from pypdf import PdfReader, PdfWriter

from classroom.services import (
    DocumentTextExtractor,
    HomeworkDocService,
    ValidationProblemError,
)

HEBREW_PDF = pathlib.Path(__file__).parent / "testdata" / "hebrew.pdf"


def build_pdf(*page_texts: str) -> bytes:
    """Minimal ASCII PDF; an empty string gives a blank page."""
    count = len(page_texts)
    kids = " ".join(f"{4 + i * 2} 0 R" for i in range(count))
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {count} >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for i, text in enumerate(page_texts):
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET" if text else ""
        objects.append(
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + i * 2} 0 R >>"
        )
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n".encode("ascii")
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    ).encode()
    return bytes(out)


def build_pptx() -> bytes:
    """Slide 1: title, table, notes. Slide 2: blank. Slide 3: grouped text box."""
    prs = Presentation()
    blank = prs.slide_layouts[6]

    first = prs.slides.add_slide(blank)
    box = first.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1))
    box.text_frame.text = "Polymorphism"
    table = first.shapes.add_table(1, 2, Inches(1), Inches(3), Inches(4), Inches(1)).table
    table.cell(0, 0).text = "Animal"
    table.cell(0, 1).text = "speak"
    first.notes_slide.notes_text_frame.text = "Mention overriding"

    prs.slides.add_slide(blank)

    third = prs.slides.add_slide(blank)
    group = third.shapes.add_group_shape()
    inner = group.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1))
    inner.text_frame.text = "Grouped text"

    buffer = io.BytesIO()
    prs.save(buffer)
    return buffer.getvalue()


def test_pdf_page_numbers_and_blank_pages():
    result = DocumentTextExtractor.extract(".PDF", build_pdf("First page", "", "Third page"))
    assert result.page_count == 3
    assert [(p.number, p.text) for p in result.pages] == [(1, "First page"), (3, "Third page")]
    assert result.pages_without_text == [2]
    assert result.text_length == len("First page") + len("Third page")


def test_scanned_or_blank_pdf_returns_no_pages_but_true_count():
    result = DocumentTextExtractor.extract(".pdf", build_pdf("", ""))
    assert result.pages == []
    assert result.page_count == 2
    assert result.pages_without_text == [1, 2]


def test_hebrew_line_keeps_word_order():
    result = DocumentTextExtractor.extract(".pdf", HEBREW_PDF.read_bytes())
    lines = [line.strip() for page in result.pages for line in page.text.split("\n")]
    assert "פולימורפיזם בתכנות מונחה עצמים" in lines


def test_pptx_slides_tables_groups_and_speaker_notes():
    result = DocumentTextExtractor.extract(".pptx", build_pptx())
    assert result.page_count == 3
    assert [p.number for p in result.pages] == [1, 3]
    assert result.pages[0].text == (
        "Polymorphism\nAnimal | speak\n[Speaker Notes]\nMention overriding"
    )
    assert result.pages[1].text == "Grouped text"
    assert result.pages_without_text == [2]


@pytest.mark.parametrize("ext", [".pdf", ".pptx"])
def test_damaged_file(ext):
    with pytest.raises(ValidationProblemError, match="could not be read"):
        DocumentTextExtractor.extract(ext, b"definitely not a document")


def test_password_protected_pdf():
    writer = PdfWriter()
    writer.append(PdfReader(io.BytesIO(build_pdf("Secret"))))
    writer.encrypt("pw", algorithm="RC4-128")
    buffer = io.BytesIO()
    writer.write(buffer)
    with pytest.raises(ValidationProblemError, match="password-protected"):
        DocumentTextExtractor.extract(".pdf", buffer.getvalue())


@pytest.mark.parametrize("ext", [".ppt", ".docx", ""])
def test_unsupported_type(ext):
    with pytest.raises(ValidationProblemError, match="Unsupported file type"):
        DocumentTextExtractor.extract(ext, b"data")


def test_pptx_decompression_bomb_is_refused(monkeypatch):
    monkeypatch.setattr(DocumentTextExtractor, "MAX_PPTX_UNCOMPRESSED_BYTES", 1000)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("big.xml", b"0" * 5000)
    with pytest.raises(ValidationProblemError, match="too large"):
        DocumentTextExtractor.extract(".pptx", buffer.getvalue())


def test_nul_characters_and_newlines_are_normalised():
    assert DocumentTextExtractor._clean(" a\x00b\r\nc\rd\x0be ") == "ab\nc\nd\ne"


def test_homework_text_format_is_unchanged():
    assert HomeworkDocService.extract_text(".pdf", build_pdf("One", "", "Three")) == (
        "[Page 1]\nOne\n\n[Page 3]\nThree"
    )
    slides = HomeworkDocService.extract_text(".pptx", build_pptx())
    assert slides.startswith("[Slide 1]\nPolymorphism\n")
    assert slides.endswith("\n\n[Slide 3]\nGrouped text")


def test_homework_swallows_errors_and_truncates(monkeypatch):
    assert HomeworkDocService.extract_text(".pdf", b"broken") == ""
    assert HomeworkDocService.extract_text(".pptx", b"broken") == ""
    monkeypatch.setattr(HomeworkDocService, "MAX_EXTRACTED_CHARS", 10)
    assert len(HomeworkDocService.extract_text(".pdf", build_pdf("A long line of text"))) == 10
