import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command

from classroom.models import (
    Comment,
    Course,
    CourseRosterEntry,
    HomeworkAssignment,
    HomeworkSubmission,
    LectureSession,
)
from classroom.services.validators import StudentIdentityValidator

DEMO_ROSTER_IDS = ["318920105", "318920113", "318920121", "318920139"]


def _counts():
    return {
        "users": get_user_model().objects.count(),
        "courses": Course.objects.count(),
        "roster": CourseRosterEntry.objects.count(),
        "sessions": LectureSession.objects.count(),
        "comments": Comment.objects.count(),
        "homework": HomeworkAssignment.objects.count(),
        "submissions": HomeworkSubmission.objects.count(),
    }


@pytest.mark.django_db
def test_seed_demo_runs_on_empty_database():
    call_command("seed_demo")

    course = Course.objects.get(code="CS101", semester="2026-A")
    assert sorted(
        CourseRosterEntry.objects.filter(course=course).values_list("student_id", flat=True)
    ) == sorted(DEMO_ROSTER_IDS)
    assert LectureSession.objects.filter(session_code="DEMO26").exists()


@pytest.mark.django_db
def test_seed_demo_roster_ids_are_valid_israeli_ids():
    for sid in DEMO_ROSTER_IDS:
        StudentIdentityValidator.validate_israeli_id(sid)


@pytest.mark.django_db
def test_seed_demo_twice_creates_no_duplicates():
    call_command("seed_demo")
    first = _counts()

    call_command("seed_demo")
    second = _counts()

    assert second == first
    assert first["comments"] >= 1
    assert first["submissions"] == 1


@pytest.mark.django_db
def test_seed_demo_repairs_partial_older_run():
    # Simulate an older failed run: course, invalid roster IDs and the session exist,
    # but the Q&A, poll and homework submission were never created.
    user = get_user_model().objects.create_user(username="lecturer", password="x")
    course = Course.objects.create(
        lecturer=user, code="CS101", semester="2026-A", title="Intro"
    )
    CourseRosterEntry.objects.create(course=course, student_id="318920100", full_name="Old")
    LectureSession.objects.create(course=course, session_code="DEMO26", title="Lecture 05")

    call_command("seed_demo")
    call_command("seed_demo")

    assert not CourseRosterEntry.objects.filter(course=course, student_id="318920100").exists()
    assert sorted(
        CourseRosterEntry.objects.filter(course=course).values_list("student_id", flat=True)
    ) == sorted(DEMO_ROSTER_IDS)
    session = LectureSession.objects.get(session_code="DEMO26")
    assert Comment.objects.filter(session=session).count() == 1
    assert session.polls.count() == 1
    assert HomeworkSubmission.objects.count() == 1
