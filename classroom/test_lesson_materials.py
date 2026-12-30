"""Lesson materials: FR-001 to FR-005."""

import io
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import MagicMock
from urllib.parse import quote

import pytest
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection, connections
from django.test import Client
from pptx import Presentation

from classroom import testing
from classroom.models import LectureSession, LessonMaterial
from classroom.services import (
    DocumentTextExtractor,
    LessonMaterialService,
    ValidationProblemError,
)
from classroom.test_document_text import build_pdf

STUDENT_ID = testing.ROSTER[0][0]
WARNING = (
    "Students can download this file exactly as you upload it, including any speaker "
    "notes. Please upload a version suitable for students."
)


def make_pptx(*slide_texts: str) -> bytes:
    """One slide per text; an empty text gives a slide without readable text."""
    presentation = Presentation()
    for text in slide_texts or ("Encapsulation",):
        slide = presentation.slides.add_slide(presentation.slide_layouts[6])
        if text:
            slide.shapes.add_textbox(0, 0, 900000, 900000).text_frame.text = text
    buffer = io.BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()


def base_url(session) -> str:
    return f"/api/v1/sessions/{session.session_code}/materials/"


def upload(client, session, name="week1.pptx", data=None):
    data = make_pptx() if data is None else data
    return client.post(base_url(session), {"file": SimpleUploadedFile(name, data)})


def add(session, name="week1.pptx", data=None):
    data = make_pptx() if data is None else data
    return LessonMaterialService.add(session, ContentFile(data, name=name))


def other_lecturer_client():
    user = get_user_model().objects.create_user(username="other", password="pass12345")
    return testing.lecturer_client(user)


@pytest.fixture
def session(course_session):
    return course_session[1]


@pytest.fixture
def student():
    return testing.student_client(STUDENT_ID)


# --- upload, list, remove (FR-001, FR-002) -----------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize(
    "name,data,content_type",
    [
        ("notes.pdf", build_pdf("Objects", "Classes"), "application/pdf"),
        (
            "Slides.PPTX",
            make_pptx("Objects", "Classes"),
            "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ),
    ],
)
def test_lecturer_uploads_and_lists_supported_files(
    session, lecturer_client, name, data, content_type
):
    response = upload(lecturer_client, session, name, data)
    assert response.status_code == 201
    body = response.json()
    assert body["name"] == name
    assert body["size"] == len(data)
    assert body["page_count"] == 2
    assert body["pages_without_text"] == []
    assert body["download_url"] == f"{base_url(session)}{body['id']}/download/"

    material = LessonMaterial.objects.get(pk=body["id"])
    assert material.content_type == content_type
    assert [p["number"] for p in material.pages] == [1, 2]
    assert material.text_length == len("Objects") + len("Classes")
    assert lecturer_client.get(base_url(session)).json()["materials"] == [body]


@pytest.mark.django_db
def test_pages_without_text_are_reported_to_the_lecturer_only(
    session, lecturer_client, student
):
    upload(lecturer_client, session, data=make_pptx("Intro", "", "End"))

    for_lecturer = lecturer_client.get(base_url(session)).json()["materials"][0]
    for_student = student.get(base_url(session)).json()["materials"][0]

    assert for_lecturer["pages_without_text"] == [2]
    assert set(for_student) == {"id", "name", "size", "page_count", "download_url"}
    assert for_student["download_url"].endswith("/download/?portal=student")


@pytest.mark.django_db
def test_portal_student_selects_the_student_view_in_the_lecturer_browser(
    session, lecturer_client
):
    add(session)
    url = base_url(session) + "?portal=student"
    # The lecturer's browser has no student cookie.
    assert lecturer_client.get(url).status_code == 403

    testing.set_student_cookies(lecturer_client, STUDENT_ID)
    material = lecturer_client.get(url).json()["materials"][0]
    assert "pages_without_text" not in material


@pytest.mark.django_db
def test_lists_do_not_load_file_bytes(session):
    add(session)
    (material,) = LessonMaterialService.list_for(session)
    assert material.get_deferred_fields() == {"data", "pages"}
    (material,) = LessonMaterialService.list_for(session, with_pages=True)
    assert material.get_deferred_fields() == {"data"}


@pytest.mark.django_db
def test_same_name_is_allowed_and_remove_deletes_only_that_file(session, lecturer_client):
    first = upload(lecturer_client, session).json()["id"]
    second = upload(lecturer_client, session).json()["id"]

    assert lecturer_client.delete(f"{base_url(session)}{first}/").status_code == 204
    assert list(LessonMaterial.objects.values_list("pk", flat=True)) == [second]
    assert lecturer_client.delete(f"{base_url(session)}{first}/").status_code == 404
    assert lecturer_client.get(f"{base_url(session)}{first}/download/").status_code == 404


@pytest.mark.django_db
def test_upload_is_allowed_when_the_lesson_is_closed(session, lecturer_client):
    session.close_session()
    assert upload(lecturer_client, session).status_code == 201


@pytest.mark.django_db
@pytest.mark.parametrize("name", ["virus.exe", "old.ppt", "notes.docx", "pdf", ""])
def test_unsupported_types_are_rejected(session, name):
    with pytest.raises(ValidationProblemError, match="PDF"):
        add(session, name=name)
    assert not LessonMaterial.objects.exists()


@pytest.mark.django_db
def test_bad_uploads_get_422(session, lecturer_client):
    cases = [
        lecturer_client.post(base_url(session)),
        upload(lecturer_client, session, "empty.pdf", b""),
        upload(lecturer_client, session, "broken.pptx", b"not a zip"),
        upload(lecturer_client, session, "notes.txt", b"hello"),
    ]
    for response in cases:
        assert response.status_code == 422
        assert response.json()["error_code"] == "VALIDATION_ERROR"
    assert not LessonMaterial.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "name,data", [("scan.pdf", build_pdf("", "")), ("pictures.pptx", make_pptx("", ""))]
)
def test_scans_without_readable_text_are_rejected(session, lecturer_client, name, data):
    response = upload(lecturer_client, session, name, data)
    assert response.status_code == 422
    assert "No readable text" in response.json()["detail"]
    assert "Scanned" in response.json()["detail"]


@pytest.mark.django_db
def test_size_is_checked_before_the_file_is_read(session):
    assert LessonMaterialService.MAX_FILE_BYTES == 20 * 1024 * 1024
    uploaded = MagicMock()
    uploaded.name = "big.pdf"
    uploaded.size = LessonMaterialService.MAX_FILE_BYTES + 1

    with pytest.raises(ValidationProblemError, match="20 MB"):
        LessonMaterialService.add(session, uploaded)
    uploaded.read.assert_not_called()


@pytest.mark.django_db
def test_file_count_limit(session, lecturer_client, settings):
    settings.LESSON_MAX_FILES = 2
    assert upload(lecturer_client, session).status_code == 201
    assert upload(lecturer_client, session).status_code == 201

    response = upload(lecturer_client, session)
    assert response.status_code == 422
    assert "at most 2 files" in response.json()["detail"]
    assert LessonMaterial.objects.count() == 2


@pytest.mark.django_db
def test_total_text_limit_never_keeps_part_of_a_file(session, lecturer_client, settings):
    settings.LESSON_MAX_TEXT_CHARS = 10
    assert upload(lecturer_client, session, data=make_pptx("123456")).status_code == 201

    response = upload(lecturer_client, session, data=make_pptx("12345"))
    assert response.status_code == 422
    assert "10 characters" in response.json()["detail"]
    assert upload(lecturer_client, session, data=make_pptx("1234")).status_code == 201
    assert sum(LessonMaterial.objects.values_list("text_length", flat=True)) == 10


@pytest.mark.django_db
@pytest.mark.parametrize(
    "raw,expected",
    [
        ("שיעור 1.pptx", "שיעור 1.pptx"),
        ("שיע\x00ור\r\n.pptx", "שיעור.pptx"),
        ("a" * 300 + ".pptx", "a" * 250 + ".pptx"),
    ],
)
def test_file_names_are_cleaned(session, raw, expected):
    assert add(session, name=raw).name == expected


def test_folders_are_removed_from_names():
    assert LessonMaterialService._clean_name("..\\..\\x/y/deck.pdf") == "deck.pdf"


@pytest.mark.django_db
def test_hebrew_name_upload_and_download(session, lecturer_client, student):
    response = upload(lecturer_client, session, "שיעור\x00 ראשון.pptx")
    assert response.status_code == 201
    assert response.json()["name"] == "שיעור ראשון.pptx"

    download = student.get(response.json()["download_url"] + "?portal=student")
    assert f"filename*=UTF-8''{quote('שיעור ראשון.pptx')}" in download["Content-Disposition"]


# --- who may do what ---------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize("who", ["other_lecturer", "anonymous", "student"])
def test_only_the_course_lecturer_may_add_or_remove(session, who):
    material = add(session)
    client = {
        "other_lecturer": other_lecturer_client,
        "anonymous": Client,
        "student": lambda: testing.student_client(STUDENT_ID),
    }[who]()

    for response in (
        upload(client, session),
        client.delete(f"{base_url(session)}{material.pk}/"),
    ):
        assert response.status_code == 403
        assert response.json()["error_code"] == "FORBIDDEN"
    assert LessonMaterial.objects.count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize(
    "client_factory",
    [other_lecturer_client, Client, lambda: testing.student_client("318920402")],
    ids=["other_lecturer", "anonymous", "student_without_access"],
)
def test_no_access_means_no_list_and_no_download(session, client_factory):
    material = add(session)
    client = client_factory()

    assert client.get(base_url(session)).status_code == 403
    assert client.get(f"{base_url(session)}{material.pk}/download/").status_code == 403


@pytest.mark.django_db
def test_csrf_is_enforced_on_upload_and_remove(session):
    client = Client(enforce_csrf_checks=True)
    client.force_login(session.course.lecturer)
    material = add(session)

    assert upload(client, session).status_code == 403
    assert client.delete(f"{base_url(session)}{material.pk}/").status_code == 403
    assert LessonMaterial.objects.count() == 1

    client.get(f"/lecturer/sessions/{session.session_code}/")
    token = client.cookies["csrftoken"].value
    created = client.post(
        base_url(session),
        {"file": SimpleUploadedFile("a.pptx", make_pptx())},
        HTTP_X_CSRFTOKEN=token,
    )
    assert created.status_code == 201
    removed = client.delete(f"{base_url(session)}{material.pk}/", HTTP_X_CSRFTOKEN=token)
    assert removed.status_code == 204


@pytest.mark.django_db
def test_wrong_method_is_405(session, lecturer_client):
    material = add(session)
    assert lecturer_client.put(base_url(session)).status_code == 405
    assert lecturer_client.get(f"{base_url(session)}{material.pk}/").status_code == 405
    assert (
        lecturer_client.post(f"{base_url(session)}{material.pk}/download/").status_code == 405
    )


@pytest.mark.django_db
def test_material_of_another_lesson_is_not_found(course_session, lecturer_client, student):
    course, session = course_session
    other = LectureSession.objects.create(course=course, session_code="OTHER1", title="L2")
    material = add(other)

    url = f"{base_url(session)}{material.pk}/"
    assert lecturer_client.get(url + "download/").status_code == 404
    assert student.get(url + "download/").status_code == 404
    assert lecturer_client.delete(url).status_code == 404
    assert LessonMaterial.objects.filter(pk=material.pk).exists()
    assert lecturer_client.get("/api/v1/sessions/NOPE/materials/").status_code == 404


# --- download (FR-005) -------------------------------------------------------


@pytest.mark.django_db
def test_download_is_byte_identical_during_and_after_the_lesson(
    session, lecturer_client, student
):
    data = make_pptx("Exact bytes")
    material_id = upload(lecturer_client, session, "deck.pptx", data).json()["id"]
    url = f"{base_url(session)}{material_id}/download/"

    for closed in (False, True):
        if closed:
            session.close_session()
        for client, target in ((lecturer_client, url), (student, url + "?portal=student")):
            response = client.get(target)
            assert response.status_code == 200
            assert response.content == data
            assert response["Content-Disposition"].startswith('attachment; filename="deck.pptx"')
            assert response["X-Content-Type-Options"] == "nosniff"
            assert "private" in response["Cache-Control"]
            assert "no-store" in response["Cache-Control"]
        assert len(student.get(base_url(session)).json()["materials"]) == 1


# --- pages (FR-004) and seed -------------------------------------------------


@pytest.mark.django_db
def test_lecturer_page_always_shows_the_download_warning(session, lecturer_client):
    url = f"/lecturer/sessions/{session.session_code}/"
    for _ in range(2):  # without files, then with one
        page = lecturer_client.get(url).content.decode()
        assert WARNING in page
        assert 'accept=".pdf,.pptx"' in page
        add(session)


@pytest.mark.django_db
def test_student_page_has_the_lesson_files_card(session, student):
    page = student.get(f"/s/{session.session_code}/").content.decode()
    assert 'id="stu-materials-card"' in page
    assert f"{base_url(session)}?portal=student" in page


@pytest.mark.django_db
def test_seed_adds_the_sample_file_once():
    call_command("seed_demo")
    call_command("seed_demo")

    material = LessonMaterial.objects.get(session__session_code="DEMO26")
    assert material.name == "oop-basics.pptx"
    assert material.page_count == 4
    text = " ".join(page["text"] for page in material.pages)
    for topic in ("Encapsulation", "Inheritance", "Polymorphism", "Composition"):
        assert topic in text


# --- two uploads at once -----------------------------------------------------


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("limit", ["files", "text"])
def test_two_uploads_at_once_cannot_pass_the_limit(monkeypatch, settings, limit):
    _, session = testing.create_course_with_active_session()
    add(session, data=make_pptx("12345"))
    if limit == "files":
        settings.LESSON_MAX_FILES = 2
    else:
        settings.LESSON_MAX_TEXT_CHARS = 10

    # Both uploads finish extracting before either locks the lesson, and the insert
    # is slow, so without the lock both would pass the check.
    barrier = threading.Barrier(2, timeout=10)
    real_extract = DocumentTextExtractor.extract
    real_create = LessonMaterial.objects.create
    in_transaction = []

    def extract(ext, raw_bytes):
        in_transaction.append(connection.in_atomic_block)
        document = real_extract(ext, raw_bytes)
        barrier.wait()
        return document

    def slow_create(**kwargs):
        time.sleep(0.5)
        return real_create(**kwargs)

    data = make_pptx("12345")
    monkeypatch.setattr(DocumentTextExtractor, "extract", extract)
    monkeypatch.setattr(LessonMaterial.objects, "create", slow_create)

    def attempt(_idx: int) -> str:
        connections.close_all()
        try:
            add(session, data=data)
            return "ok"
        except ValidationProblemError:
            return "rejected"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, range(2)))

    assert sorted(results) == ["ok", "rejected"]
    assert in_transaction == [False, False]
    assert LessonMaterial.objects.filter(session=session).count() == 2
