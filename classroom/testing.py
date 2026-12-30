"""Plain test helpers shared by the test modules (fixtures live in conftest.py)."""

from urllib.parse import quote

from django.contrib.auth import get_user_model
from django.core.signing import get_cookie_signer
from django.test import Client

from classroom.models import Course, CourseRosterEntry, LectureSession
from classroom.views import STUDENT_COOKIE_NAME, STUDENT_NAME_COOKIE_NAME

# (student_id, full_name) pairs with valid Israeli ID check digits.
ROSTER = (
    ("318920105", "Dana Levi"),
    ("318920204", "Noam Cohen"),
    ("318920303", "יונתן צפניה"),
)


def set_student_cookies(client: Client, student_id: str, student_name: str | None = None) -> Client:
    """Give `client` the same signed identity cookies the server would set."""
    values = {STUDENT_COOKIE_NAME: student_id}
    if student_name:
        values[STUDENT_NAME_COOKIE_NAME] = quote(student_name, safe="")
    for name, value in values.items():
        client.cookies[name] = get_cookie_signer(salt=name).sign(value)
    return client


def student_client(student_id: str, student_name: str | None = None) -> Client:
    return set_student_cookies(Client(), student_id, student_name)


def lecturer_client(user) -> Client:
    client = Client()
    client.force_login(user)
    return client


def create_course_with_active_session(lecturer=None, code: str = "CS101"):
    """Return (course, session): a course with ROSTER and a started (ACTIVE) session."""
    if lecturer is None:
        lecturer = get_user_model().objects.create_user(
            username=f"lecturer_{code.lower()}", password="pass12345"
        )
    course = Course.objects.create(
        lecturer=lecturer, code=code, title="Test Course", semester="2026-A"
    )
    for student_id, full_name in ROSTER:
        CourseRosterEntry.objects.create(
            course=course, student_id=student_id, full_name=full_name
        )
    session = LectureSession.objects.create(
        course=course,
        session_code=f"T_{code}",
        title="Lecture 01",
        status=LectureSession.Status.ACTIVE,
    )
    return course, session
