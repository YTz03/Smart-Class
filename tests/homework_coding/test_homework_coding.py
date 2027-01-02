import pathlib

import pytest

from classroom.views import _extract_student_identity_from_submission

HW_DIR = pathlib.Path(__file__).resolve().parent
SUBMISSIONS_DIR = HW_DIR / "submissions"


def test_extract_identity_full_id_and_name():
    """Verify full ID and name extraction from Python comment headers.

    - Sent to: classroom.views._extract_student_identity_from_submission
    - Input: tests/homework_coding/submissions/100000001_alice.py
    - Expected Output: ('100000001', 'Alice Cohen', '')
    """
    content = (SUBMISSIONS_DIR / "100000001_alice.py").read_text(encoding="utf-8")
    sid, sname, warning = _extract_student_identity_from_submission(
        "100000001_alice.py", content, {}
    )
    assert sid == "100000001"
    assert sname == "Alice Cohen"
    assert warning == ""


def test_extract_identity_id_only_connects_to_roster():
    """Verify ID-only submission connects to an existing roster student.

    - Sent to: classroom.views._extract_student_identity_from_submission
    - Input: 100000002_bob.py (ID only) with roster containing 100000002 -> Bob Levi
    - Expected Output: ('100000002', 'Bob Levi', '')
    """
    content = (SUBMISSIONS_DIR / "100000002_bob.py").read_text(encoding="utf-8")
    sid, sname, warning = _extract_student_identity_from_submission(
        "100000002_bob.py", content, {"100000002": "Bob Levi"}
    )
    assert sid == "100000002"
    assert sname == "Bob Levi"
    assert warning == ""


def test_extract_identity_name_only_flags_when_not_in_roster():
    """Verify name-only submission is kept and flagged when not in roster.

    - Sent to: classroom.views._extract_student_identity_from_submission
    - Input: carol_hw.py (name only) with non-matching roster
    - Expected Output: NAME_ placeholder ID and UNMATCHED warning
    """
    content = (SUBMISSIONS_DIR / "100000003_carol.py").read_text(encoding="utf-8")
    sid, sname, warning = _extract_student_identity_from_submission(
        "carol_hw.py", content, {"999999999": "Other Student"}
    )
    assert sid.startswith("NAME_")
    assert sname == "Carol Mizrahi"
    assert warning.startswith("UNMATCHED:")


def test_extract_identity_missing_both_flags_unmatched():
    """Verify submission missing both name and ID is still accepted and flagged.

    - Sent to: classroom.views._extract_student_identity_from_submission
    - Input: mystery_submission.py (no name or ID)
    - Expected Output: UNMATCHED_ placeholder ID and UNMATCHED warning
    """
    content = (SUBMISSIONS_DIR / "100000005_eve.py").read_text(encoding="utf-8")
    sid, sname, warning = _extract_student_identity_from_submission(
        "mystery_submission.py", content, {"100000001": "Alice Cohen"}
    )
    assert sid.startswith("UNMATCHED_")
    assert warning.startswith("UNMATCHED:")


def test_coding_assignment_fixture_present():
    """Verify the coding assignment brief exists in tests/homework_coding/.

    - Sent to: filesystem fixture check
    - Input: tests/homework_coding/assignment.txt
    - Expected Output: Non-empty assignment brief mentioning ShoppingCart
    """
    brief = (HW_DIR / "assignment.txt").read_text(encoding="utf-8")
    assert "ShoppingCart" in brief and "apply_discount" in brief
