"""Homework grading must not send names, IDs or repository URLs to the AI."""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from django.contrib.auth import get_user_model

from classroom.models import (
    Course,
    CourseRosterEntry,
    HomeworkAssignment,
    HomeworkSubmission,
)
from classroom.services import GeminiAIService, GeminiUnavailableError, GitHubRepoError

FETCH = "classroom.services.github_repo.GitHubRepoService.fetch_public_repo_sources"

# (student_id, name on the submission, name on the roster); listed in label order S1..S3
STUDENTS = [
    ("111111118", "Dana Levi", "Dana Levi-Roster"),
    ("222222226", "Noam Cohen", "Noam Cohen"),
    ("333333334", "יונתן צפניה", "יונתן צפניה"),
]
IDENTIFYING = [
    "111111118", "222222226", "333333334",
    "Dana Levi", "dana levi", "Levi-Roster", "Noam Cohen", "NOAM COHEN", "יונתן צפניה",
    "github.com/danalevi", "danalevi/", "noamc/",
]


@pytest.fixture
def assignment(db, settings):
    settings.GEMINI_API_KEY = "test-key"
    lecturer = get_user_model().objects.create_user(username="prof_priv", password="x")
    course = Course.objects.create(
        lecturer=lecturer, code="PRIV1", title="OOP", semester="2026-A"
    )
    hw = HomeworkAssignment.objects.create(course=course, title="Ex1", prompt="Solve Q1.")
    for sid, name, roster_name in STUDENTS:
        CourseRosterEntry.objects.create(course=course, student_id=sid, full_name=roster_name)
    HomeworkSubmission.objects.create(
        assignment=hw,
        student_id="111111118",
        student_name="Dana Levi",
        submission_type=HomeworkSubmission.SubmissionType.GITHUB_URL,
        github_url="https://github.com/danalevi/solution",
    )
    HomeworkSubmission.objects.create(
        assignment=hw,
        student_id="222222226",
        student_name="Noam Cohen",
        submission_type=HomeworkSubmission.SubmissionType.GITHUB_URL,
        github_url="https://github.com/noamc/hw1.git",
    )
    HomeworkSubmission.objects.create(
        assignment=hw,
        student_id="333333334",
        student_name="יונתן צפניה",
        code_content=(
            "# by יונתן צפניה (333333334), with NOAM COHEN and Dana Levi-Roster\n"
            "# see https://github.com/danalevi/solution and ex1_111111118.py\n"
            "serial = 91111111189\n"
            "print('ok')"
        ),
    )
    return hw


def fake_fetch(url):
    if "noamc" in url:
        raise GitHubRepoError("GitHub repository 'noamc/hw1' was not found or is private.")
    return "# author: dana levi 111111118\n# git clone git@github.com:danalevi/solution.git\npass"


def grade(assignment, reviews):
    client = MagicMock()
    client.models.generate_content.return_value = SimpleNamespace(
        text=json.dumps({"cohort_summary": "Fine.", "reviews": reviews})
    )
    with patch(FETCH, side_effect=fake_fetch), patch(
        "classroom.services.gemini_ai.GeminiAIService._get_client", return_value=client
    ):
        GeminiAIService.run_batch_homework_review(assignment)
    assignment.refresh_from_db()
    return client.models.generate_content.call_args.kwargs["contents"]


def review(label, score):
    return {
        "student_label": label,
        "score": score,
        "qualitative_feedback": f"feedback {score}",
        "anonymized_peer_insight": f"insight {score}",
    }


def results(assignment):
    return {s.student_id: (s.score, s.qualitative_feedback) for s in assignment.submissions.all()}


def test_no_names_ids_or_repo_urls_are_sent(assignment):
    sent = grade(assignment, [review("S1", 90)])
    # Only whole matches are replaced: a longer number that contains an ID stays.
    assert "91111111189" in sent
    for value in IDENTIFYING:
        assert value not in sent.replace("91111111189", ""), value
    for label in ("S1", "S2", "S3"):
        assert f"--- SUBMISSION {label} |" in sent
    assert "[student]" in sent
    assert "[repository]" in sent
    assert "[REPOSITORY FETCH ERROR: the repository could not be read]" in sent
    # The lecturer still sees why the fetch failed.
    assert "noamc/hw1" in assignment.submissions.get(student_id="222222226").fetch_error


def test_results_reach_the_right_student_in_any_order(assignment):
    grade(assignment, [review("S3", 60), review("S1", 90), review("S2", 30)])
    assert results(assignment) == {
        "111111118": (90, "feedback 90"),
        "222222226": (30, "feedback 30"),
        "333333334": (60, "feedback 60"),
    }
    assert assignment.cohort_summary["average_score"] == 60.0
    assert assignment.cohort_summary["evaluated_count"] == 3


def test_unknown_and_repeated_labels_are_ignored(assignment):
    grade(
        assignment,
        [review("S2", 80), review("S9", 0), review("S2", 10), review("111111118", 0), review("S1", 100)],
    )
    assert results(assignment) == {
        "111111118": (100, "feedback 100"),
        "222222226": (80, "feedback 80"),
        "333333334": (None, ""),
    }
    assert assignment.cohort_summary["average_score"] == 90.0
    assert assignment.cohort_summary["evaluated_count"] == 2


def test_reply_without_any_known_label_fails_and_keeps_grades(assignment):
    with pytest.raises(GeminiUnavailableError):
        grade(assignment, [review("S9", 50)])
    assignment.refresh_from_db()
    assert assignment.analysis_status == HomeworkAssignment.AnalysisStatus.FAILED
    assert all(score is None for score, _ in results(assignment).values())
