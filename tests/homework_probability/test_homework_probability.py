import pathlib

import pytest

from classroom.views import _extract_student_identity_from_submission

HW_DIR = pathlib.Path(__file__).resolve().parent

EXPECTED_STUDENTS = {
    "100000001_alice.txt": ("100000001", "Alice Cohen"),
    "100000002_bob.txt": ("100000002", "Bob Levi"),
    "100000003_carol.txt": ("100000003", "Carol Mizrahi"),
    "100000004_david.txt": ("100000004", "David Peretz"),
    "100000005_eve.txt": ("100000005", "Eve Sharon"),
}


@pytest.mark.parametrize("filename,expected", list(EXPECTED_STUDENTS.items()))
def test_extract_identity_from_probability_submission(filename, expected):
    """Verify student ID and full name are extracted from each probability submission file.

    - Sent to: classroom.views._extract_student_identity_from_submission
    - Input: Raw text from tests/homework_probability/<filename> and empty roster map
    - Expected Output: Matching (student_id, student_name) tuple
    """
    content = (HW_DIR / filename).read_text(encoding="utf-8")
    sid, sname = _extract_student_identity_from_submission(filename, content, {})
    assert (sid, sname) == expected


def test_probability_assignment_fixture_present():
    """Verify the probability assignment brief exists in tests/homework_probability/.

    - Sent to: filesystem fixture check
    - Input: tests/homework_probability/assignment.txt
    - Expected Output: Non-empty assignment brief text
    """
    brief = (HW_DIR / "assignment.txt").read_text(encoding="utf-8")
    assert "Question 1" in brief and "Question 2" in brief
