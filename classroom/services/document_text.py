"""Numbered page text from PDF and PowerPoint files (used by lessons and homework)."""

import io
import threading
import zipfile
from dataclasses import dataclass, field

import pypdfium2
import pypdfium2.raw as pdfium_raw
from pptx import Presentation

from classroom.services.errors import ValidationProblemError

# PDFium is not thread-safe: every call into it must hold this lock.
_PDFIUM_LOCK = threading.Lock()


@dataclass(frozen=True)
class PageText:
    number: int
    text: str


@dataclass(frozen=True)
class ExtractedDocument:
    pages: list[PageText] = field(default_factory=list)  # only pages that have text
    page_count: int = 0

    @property
    def text_length(self) -> int:
        return sum(len(page.text) for page in self.pages)

    @property
    def pages_without_text(self) -> list[int]:
        with_text = {page.number for page in self.pages}
        return [n for n in range(1, self.page_count + 1) if n not in with_text]


class DocumentTextExtractor:
    MAX_PPTX_UNCOMPRESSED_BYTES = 300 * 1024 * 1024

    @classmethod
    def extract(cls, ext: str, raw_bytes: bytes) -> ExtractedDocument:
        ext = str(ext or "").lower()
        if ext == ".pdf":
            return cls._extract_pdf(raw_bytes)
        if ext == ".pptx":
            return cls._extract_pptx(raw_bytes)
        raise ValidationProblemError(
            f"Unsupported file type '{ext or 'none'}'. Please upload a PDF (.pdf) "
            "or PowerPoint (.pptx) file."
        )

    @staticmethod
    def _clean(text: str) -> str:
        # PostgreSQL rejects NUL characters in text columns.
        text = (text or "").replace("\x00", "")
        text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x0b", "\n")
        return text.strip()

    @classmethod
    def _extract_pdf(cls, raw_bytes: bytes) -> ExtractedDocument:
        try:
            with _PDFIUM_LOCK:
                return cls._read_pdf(raw_bytes)
        except pypdfium2.PdfiumError as exc:
            if (
                getattr(exc, "err_code", None) == pdfium_raw.FPDF_ERR_PASSWORD
                or "password" in str(exc).lower()
            ):
                raise ValidationProblemError(
                    "This PDF is password-protected. Please remove the password and upload it again."
                ) from exc
            raise cls._damaged("PDF") from exc
        except Exception as exc:
            raise cls._damaged("PDF") from exc

    @classmethod
    def _read_pdf(cls, raw_bytes: bytes) -> ExtractedDocument:
        document = pypdfium2.PdfDocument(raw_bytes)
        try:
            pages: list[PageText] = []
            page_count = len(document)
            for index in range(page_count):
                page = document[index]
                try:
                    textpage = page.get_textpage()
                    try:
                        text = cls._clean(textpage.get_text_range())
                    finally:
                        textpage.close()
                finally:
                    page.close()
                if text:
                    pages.append(PageText(index + 1, text))
            return ExtractedDocument(pages=pages, page_count=page_count)
        finally:
            document.close()

    @classmethod
    def _extract_pptx(cls, raw_bytes: bytes) -> ExtractedDocument:
        try:
            with zipfile.ZipFile(io.BytesIO(raw_bytes)) as archive:
                total = sum(info.file_size for info in archive.infolist())
            if total > cls.MAX_PPTX_UNCOMPRESSED_BYTES:
                raise ValidationProblemError(
                    "This PowerPoint file is too large once unpacked. "
                    "Please reduce its size and upload it again."
                )
            presentation = Presentation(io.BytesIO(raw_bytes))
            pages: list[PageText] = []
            page_count = 0
            for number, slide in enumerate(presentation.slides, start=1):
                page_count = number
                parts: list[str] = []
                cls._collect_shapes_text(slide.shapes, parts)
                if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
                    notes = slide.notes_slide.notes_text_frame.text.strip()
                    if notes:
                        parts.append(f"[Speaker Notes]\n{notes}")
                text = cls._clean("\n".join(parts))
                if text:
                    pages.append(PageText(number, text))
        except ValidationProblemError:
            raise
        except Exception as exc:
            raise cls._damaged("PowerPoint") from exc
        return ExtractedDocument(pages=pages, page_count=page_count)

    @classmethod
    def _collect_shapes_text(cls, shapes, parts: list[str]) -> None:
        for shape in shapes:
            if getattr(shape, "has_text_frame", False):
                text = shape.text_frame.text.strip()
                if text:
                    parts.append(text)
            if getattr(shape, "has_table", False):
                for row in shape.table.rows:
                    cells = [c.text.strip() for c in row.cells if c.text.strip()]
                    if cells:
                        parts.append(" | ".join(cells))
            if hasattr(shape, "shapes"):
                cls._collect_shapes_text(shape.shapes, parts)

    @staticmethod
    def _damaged(kind: str) -> ValidationProblemError:
        return ValidationProblemError(
            f"This {kind} file could not be read. It may be damaged or protected. "
            "Please save it again and re-upload it."
        )
