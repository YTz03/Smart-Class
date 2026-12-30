"""Shared pytest fixtures for the classroom app."""

from unittest.mock import MagicMock

import pytest

from classroom import testing
from classroom.services.gemini_client import GeminiClient
from classroom.services.lesson_closing import LessonClosingService


@pytest.fixture
def student_client():
    """Factory: student_client(student_id, student_name=None) -> Client with signed cookies."""
    return testing.student_client


@pytest.fixture
def course_session(db):
    """(course, session) with the standard roster and an ACTIVE session."""
    return testing.create_course_with_active_session()


@pytest.fixture
def lecturer_client(course_session):
    """Client logged in as the lecturer who owns `course_session`."""
    course, _ = course_session
    return testing.lecturer_client(course.lecturer)


@pytest.fixture
def fake_gemini(monkeypatch):
    """Replace the Gemini client with a MagicMock.

    Set `fake_gemini.models.generate_content.return_value` (or `.side_effect`);
    calls are recorded in `fake_gemini.models.generate_content.call_args_list`.
    """
    client = MagicMock(name="gemini_client")
    monkeypatch.setattr(GeminiClient, "get_client", staticmethod(lambda: client))
    return client


@pytest.fixture(autouse=True)
def summary_jobs(monkeypatch):
    """Keep closing a lesson from starting a thread; the jobs it would run are listed."""
    jobs = []
    monkeypatch.setattr(LessonClosingService, "_start_thread", jobs.append)
    return jobs
