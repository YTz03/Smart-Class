import io
import pathlib
from urllib.parse import quote

from docx import Document as DocxDocument
from pptx import Presentation
from pypdf import PdfReader

from classroom.models import HomeworkAssignment
from classroom.services.errors import ValidationProblemError


class HomeworkDocService:
    """Validate, store, extract text from, and safely serve assignment documents."""

    MAX_FILE_BYTES = 20 * 1024 * 1024  # 20 MB
    MAX_EXTRACTED_CHARS = 50_000

    ALLOWED_MIME_BY_EXT = {
        ".pdf": "application/pdf",
        ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ".ppt": "application/vnd.ms-powerpoint",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".doc": "application/msword",
        ".txt": "text/plain; charset=utf-8",
        ".md": "text/markdown; charset=utf-8",
    }

    @classmethod
    def parse_uploaded_document(cls, uploaded_file) -> dict:
        if uploaded_file is None:
            raise ValidationProblemError("Please choose a file to upload.")

        raw_name = getattr(uploaded_file, "name", "") or "assignment"
        safe_name = pathlib.Path(raw_name).name.strip()[:255] or "assignment"
        ext = pathlib.Path(safe_name).suffix.lower()
        if ext not in cls.ALLOWED_MIME_BY_EXT:
            allowed = ", ".join(sorted(cls.ALLOWED_MIME_BY_EXT))
            raise ValidationProblemError(
                f"Unsupported document format '{ext or 'none'}'. Allowed: {allowed}."
            )

        raw_bytes = uploaded_file.read()
        if not raw_bytes:
            raise ValidationProblemError("Uploaded assignment document is empty.")
        if len(raw_bytes) > cls.MAX_FILE_BYTES:
            raise ValidationProblemError(
                "Assignment document exceeds the 20 MB maximum file size."
            )

        extracted_text = cls.extract_text(ext, raw_bytes)
        return {
            "name": safe_name,
            "content_type": cls.ALLOWED_MIME_BY_EXT[ext],
            "size": len(raw_bytes),
            "data": raw_bytes,
            "extracted_text": extracted_text,
        }

    @classmethod
    def extract_text(cls, ext: str, raw_bytes: bytes) -> str:
        ext = ext.lower()
        try:
            if ext in (".txt", ".md"):
                text = raw_bytes.decode("utf-8-sig", errors="replace").strip()
            elif ext == ".pdf":
                text = cls._extract_pdf_text(raw_bytes)
            elif ext == ".pptx":
                text = cls._extract_pptx_text(raw_bytes)
            elif ext == ".docx":
                text = cls._extract_docx_text(raw_bytes)
            else:
                text = ""
        except Exception:
            text = ""
        return text[: cls.MAX_EXTRACTED_CHARS]

    @staticmethod
    def _extract_pdf_text(raw_bytes: bytes) -> str:
        reader = PdfReader(io.BytesIO(raw_bytes))
        pages = []
        for idx, page in enumerate(reader.pages, start=1):
            content = (page.extract_text() or "").strip()
            if content:
                pages.append(f"[Page {idx}]\n{content}")
        return "\n\n".join(pages)

    @classmethod
    def _extract_pptx_text(cls, raw_bytes: bytes) -> str:
        prs = Presentation(io.BytesIO(raw_bytes))
        slides_out = []
        for idx, slide in enumerate(prs.slides, start=1):
            parts: list[str] = []
            cls._collect_shapes_text(slide.shapes, parts)
            if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
                notes = slide.notes_slide.notes_text_frame.text.strip()
                if notes:
                    parts.append(f"[Speaker Notes]\n{notes}")
            if parts:
                slides_out.append(f"[Slide {idx}]\n" + "\n".join(parts))
        return "\n\n".join(slides_out)

    @classmethod
    def _collect_shapes_text(cls, shapes, parts: list[str]) -> None:
        for shape in shapes:
            if getattr(shape, "has_text_frame", False):
                txt = shape.text_frame.text.strip()
                if txt:
                    parts.append(txt)
            if getattr(shape, "has_table", False):
                for row in shape.table.rows:
                    cells = [c.text.strip() for c in row.cells if c.text.strip()]
                    if cells:
                        parts.append(" | ".join(cells))
            if hasattr(shape, "shapes"):
                cls._collect_shapes_text(shape.shapes, parts)

    @staticmethod
    def _extract_docx_text(raw_bytes: bytes) -> str:
        doc = DocxDocument(io.BytesIO(raw_bytes))
        blocks = []
        for para in doc.paragraphs:
            txt = para.text.strip()
            if txt:
                blocks.append(txt)
        for table in doc.tables:
            for row in table.rows:
                cells = [c.text.strip() for c in row.cells if c.text.strip()]
                if cells:
                    blocks.append(" | ".join(cells))
        return "\n\n".join(blocks)

    @classmethod
    def apply_attachment(
        cls, assignment: HomeworkAssignment, parsed_doc: dict, save: bool = True
    ) -> HomeworkAssignment:
        assignment.attachment_name = parsed_doc["name"]
        assignment.attachment_content_type = parsed_doc["content_type"]
        assignment.attachment_size = parsed_doc["size"]
        assignment.attachment_data = parsed_doc["data"]
        assignment.attachment_extracted_text = parsed_doc["extracted_text"]
        if save:
            assignment.save(
                update_fields=[
                    "attachment_name",
                    "attachment_content_type",
                    "attachment_size",
                    "attachment_data",
                    "attachment_extracted_text",
                ]
            )
        return assignment

    @staticmethod
    def clear_attachment(
        assignment: HomeworkAssignment, save: bool = True
    ) -> HomeworkAssignment:
        assignment.attachment_name = ""
        assignment.attachment_content_type = ""
        assignment.attachment_size = 0
        assignment.attachment_data = None
        assignment.attachment_extracted_text = ""
        if save:
            assignment.save(
                update_fields=[
                    "attachment_name",
                    "attachment_content_type",
                    "attachment_size",
                    "attachment_data",
                    "attachment_extracted_text",
                ]
            )
        return assignment

    @staticmethod
    def build_content_disposition(filename: str, as_attachment: bool) -> str:
        clean = pathlib.Path(filename or "assignment").name.replace('"', "")
        ascii_fallback = (
            clean.encode("ascii", errors="ignore").decode("ascii").strip() or "assignment"
        )
        disposition = "attachment" if as_attachment else "inline"
        return f'{disposition}; filename="{ascii_fallback}"; filename*=UTF-8\'\'{quote(clean)}'
