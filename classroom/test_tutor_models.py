import uuid
from datetime import date

import pytest
from django.contrib import admin
from django.db import IntegrityError, transaction

from classroom.models import (
    ConfusionSummary,
    Course,
    LectureSession,
    LessonMaterial,
    TutorConversation,
    TutorDailyUsage,
    TutorMessage,
)


@pytest.fixture
def lesson(db):
    from django.contrib.auth import get_user_model

    lecturer = get_user_model().objects.create_user(username="tutor-lecturer", password="x")
    course = Course.objects.create(lecturer=lecturer, code="TT1", semester="2026-A", title="T")
    return LectureSession.objects.create(course=course, session_code="TUTOR1", title="Lesson")


def _material(session, name="week5.pptx", pages=None, page_count=0):
    return LessonMaterial.objects.create(
        session=session,
        name=name,
        content_type="application/octet-stream",
        size=10,
        data=b"x",
        pages=pages or [],
        page_count=page_count,
        text_length=0,
    )


@pytest.mark.django_db
def test_tutor_conversation_unique_per_session_student_and_browser(lesson):
    TutorConversation.objects.create(
        session=lesson, student_id="318920105", browser_key_hash="a" * 64
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        TutorConversation.objects.create(
            session=lesson, student_id="318920105", browser_key_hash="a" * 64
        )
    # A different browser of the same student is allowed.
    TutorConversation.objects.create(
        session=lesson, student_id="318920105", browser_key_hash="b" * 64
    )


@pytest.mark.django_db
def test_tutor_message_unique_per_conversation_request_and_role(lesson):
    conversation = TutorConversation.objects.create(
        session=lesson, student_id="318920105", browser_key_hash="c" * 64
    )
    request_id = uuid.uuid4()
    TutorMessage.objects.create(
        conversation=conversation,
        role=TutorMessage.Role.STUDENT,
        request_id=request_id,
        body="Question?",
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        TutorMessage.objects.create(
            conversation=conversation,
            role=TutorMessage.Role.STUDENT,
            request_id=request_id,
            body="Again",
        )
    # The tutor's answer to the same request is a different row and is allowed.
    TutorMessage.objects.create(
        conversation=conversation,
        role=TutorMessage.Role.TUTOR,
        request_id=request_id,
        body="Answer",
        kind=TutorMessage.Kind.LESSON,
    )


@pytest.mark.django_db
def test_tutor_message_kind_is_blank_for_student_messages(lesson):
    conversation = TutorConversation.objects.create(
        session=lesson, student_id="318920105", browser_key_hash="d" * 64
    )
    message = TutorMessage.objects.create(
        conversation=conversation,
        role=TutorMessage.Role.STUDENT,
        request_id=uuid.uuid4(),
        body="Hi",
    )
    assert message.kind == ""
    assert message.references == []


@pytest.mark.django_db
def test_daily_usage_unique_per_student_and_day():
    TutorDailyUsage.objects.create(student_id="318920105", day=date(2026, 5, 1))
    with pytest.raises(IntegrityError), transaction.atomic():
        TutorDailyUsage.objects.create(student_id="318920105", day=date(2026, 5, 1))
    usage = TutorDailyUsage.objects.create(student_id="318920105", day=date(2026, 5, 2))
    assert usage.count == 0


@pytest.mark.django_db
def test_deleting_lesson_cascades_to_all_tutor_models(lesson):
    _material(lesson, pages=[{"number": 1, "text": "hi"}], page_count=1)
    conversation = TutorConversation.objects.create(
        session=lesson, student_id="318920105", browser_key_hash="e" * 64
    )
    TutorMessage.objects.create(
        conversation=conversation,
        role=TutorMessage.Role.STUDENT,
        request_id=uuid.uuid4(),
        body="Q",
    )
    ConfusionSummary.objects.create(session=lesson)

    lesson.delete()

    assert not LessonMaterial.objects.exists()
    assert not TutorConversation.objects.exists()
    assert not TutorMessage.objects.exists()
    assert not ConfusionSummary.objects.exists()


@pytest.mark.django_db
def test_related_names_on_lesson(lesson):
    material = _material(lesson)
    conversation = TutorConversation.objects.create(
        session=lesson, student_id="318920105", browser_key_hash="f" * 64
    )
    summary = ConfusionSummary.objects.create(session=lesson)
    assert list(lesson.materials.all()) == [material]
    assert list(lesson.tutor_conversations.all()) == [conversation]
    assert list(lesson.confusion_summaries.all()) == [summary]


@pytest.mark.django_db
def test_page_label_for_pptx_and_pdf(lesson):
    pptx = _material(lesson, name="week5.pptx")
    pdf = _material(lesson, name="notes.pdf")
    assert pptx.page_label(12) == "Slide 12"
    assert pdf.page_label(3) == "Page 3"
    assert pdf.is_pdf and not pdf.is_pptx
    assert pptx.is_pptx and not pptx.is_pdf


@pytest.mark.django_db
def test_pages_without_text(lesson):
    material = _material(
        lesson,
        pages=[{"number": 1, "text": "a"}, {"number": 3, "text": "c"}],
        page_count=4,
    )
    assert material.pages_without_text == [2, 4]


@pytest.mark.django_db
def test_pages_without_text_empty_when_all_pages_have_text(lesson):
    material = _material(
        lesson, pages=[{"number": 1, "text": "a"}, {"number": 2, "text": "b"}], page_count=2
    )
    assert material.pages_without_text == []


@pytest.mark.django_db
def test_size_display(lesson):
    material = _material(lesson)
    material.size = 500
    assert material.size_display == "500 B"
    material.size = 2048
    assert material.size_display == "2 KB"
    material.size = 3 * 1024 * 1024
    assert material.size_display == "3.0 MB"


@pytest.mark.django_db
def test_confusion_summary_defaults_and_ordering(lesson):
    first = ConfusionSummary.objects.create(session=lesson)
    second = ConfusionSummary.objects.create(session=lesson)
    assert first.status == ConfusionSummary.Status.PENDING
    assert first.topics == []
    assert first.finished_at is None
    assert list(ConfusionSummary.objects.all()) == [second, first]


def test_tutor_models_are_not_registered_in_admin():
    for model in (
        LessonMaterial,
        TutorConversation,
        TutorMessage,
        TutorDailyUsage,
        ConfusionSummary,
    ):
        assert not admin.site.is_registered(model), model.__name__
