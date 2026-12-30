"""Lesson files: validate, store, list, remove and describe them."""

import pathlib
import unicodedata

from django.conf import settings
from django.db import transaction
from django.urls import reverse

from classroom.models import LectureSession, LessonMaterial
from classroom.services.document_text import DocumentTextExtractor
from classroom.services.errors import NotFoundProblemError, ValidationProblemError
from classroom.services.homework_docs import HomeworkDocService


class LessonMaterialService:
    MAX_FILE_BYTES = 20 * 1024 * 1024  # 20 MB
    MAX_NAME_CHARS = 255
    ALLOWED_EXTENSIONS = (".pdf", ".pptx")

    @classmethod
    def add(cls, session: LectureSession, uploaded_file) -> LessonMaterial:
        if uploaded_file is None:
            raise ValidationProblemError("Please choose a file to upload.")
        name = cls._clean_name(getattr(uploaded_file, "name", ""))
        ext = pathlib.PurePosixPath(name).suffix.lower()
        if ext not in cls.ALLOWED_EXTENSIONS:
            raise ValidationProblemError(
                "Only PDF (.pdf) and PowerPoint (.pptx) files can be added to a lesson."
            )
        # Checked before reading, so an oversized file is never loaded into memory.
        if uploaded_file.size > cls.MAX_FILE_BYTES:
            raise ValidationProblemError("The file is larger than the 20 MB limit.")
        raw_bytes = uploaded_file.read()
        if not raw_bytes:
            raise ValidationProblemError("The file is empty.")

        # Extraction can be slow, so it happens before the lesson is locked.
        document = DocumentTextExtractor.extract(ext, raw_bytes)
        if not document.pages:
            raise ValidationProblemError(
                "No readable text was found in this file. Scanned pages and pictures "
                "of text cannot be read. Please upload a version with selectable text."
            )

        with transaction.atomic():
            cls._lock_and_check_limits(session, document.text_length)
            return LessonMaterial.objects.create(
                session=session,
                name=name,
                content_type=HomeworkDocService.ALLOWED_MIME_BY_EXT[ext],
                size=len(raw_bytes),
                data=raw_bytes,
                pages=[{"number": p.number, "text": p.text} for p in document.pages],
                page_count=document.page_count,
                text_length=document.text_length,
            )

    @classmethod
    def _lock_and_check_limits(cls, session: LectureSession, new_text_length: int) -> None:
        """Lock the lesson row so two uploads at once cannot both pass the limits."""
        # no_key: uploads wait for each other, check-ins and comments do not.
        locked = (
            LectureSession.objects.select_for_update(no_key=True)
            .filter(pk=session.pk)
            .values_list("pk", flat=True)
            .first()
        )
        if locked is None:
            raise NotFoundProblemError("This lesson no longer exists.")
        lengths = list(
            LessonMaterial.objects.filter(session=session).values_list(
                "text_length", flat=True
            )
        )
        if len(lengths) >= settings.LESSON_MAX_FILES:
            raise ValidationProblemError(
                f"A lesson can have at most {settings.LESSON_MAX_FILES} files. "
                "Remove a file before adding another."
            )
        total = sum(lengths) + new_text_length
        if total > settings.LESSON_MAX_TEXT_CHARS:
            raise ValidationProblemError(
                f"This file has {new_text_length:,} characters of text, which would bring "
                f"the lesson to {total:,}. The limit for all files of a lesson is "
                f"{settings.LESSON_MAX_TEXT_CHARS:,} characters."
            )

    @classmethod
    def _clean_name(cls, raw_name: str) -> str:
        name = str(raw_name or "").replace("\\", "/").rsplit("/", 1)[-1]
        name = "".join(
            ch for ch in name if unicodedata.category(ch) not in ("Cc", "Cs")
        ).strip()
        if len(name) > cls.MAX_NAME_CHARS:
            ext = pathlib.PurePosixPath(name).suffix[: cls.MAX_NAME_CHARS]
            name = name[: cls.MAX_NAME_CHARS - len(ext)] + ext
        return name

    @staticmethod
    def list_for(session: LectureSession, *, with_pages: bool = False):
        """The lesson's files without their bytes (and, by default, without page text)."""
        deferred = ("data",) if with_pages else ("data", "pages")
        return session.materials.defer(*deferred)

    @staticmethod
    def get(session: LectureSession, material_id: int) -> LessonMaterial:
        material = session.materials.filter(pk=material_id).first()
        if material is None:
            raise NotFoundProblemError("This file was not found in this lesson.")
        return material

    @staticmethod
    def remove(session: LectureSession, material_id: int) -> None:
        deleted, _ = session.materials.filter(pk=material_id).delete()
        if not deleted:
            raise NotFoundProblemError("This file was not found in this lesson.")

    @staticmethod
    def serialize(material: LessonMaterial, for_lecturer: bool) -> dict:
        url = reverse(
            "api_lesson_material_download",
            args=[material.session.session_code, material.pk],
        )
        data = {
            "id": material.pk,
            "name": material.name,
            "size": material.size,
            "page_count": material.page_count,
            "download_url": url if for_lecturer else f"{url}?portal=student",
        }
        if for_lecturer:
            with_text = {page["number"] for page in material.pages}
            data["pages_without_text"] = [
                n for n in range(1, material.page_count + 1) if n not in with_text
            ]
        return data
