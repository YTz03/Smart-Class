import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import openpyxl
import pytest
from django.conf import settings as django_settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connections
from django.test import Client
from django.utils import timezone

from classroom.models import (
    AttendanceRecord,
    Comment,
    CommentUpvote,
    Course,
    CourseRosterEntry,
    HomeworkAssignment,
    HomeworkSubmission,
    LectureSession,
    Poll,
    PollVote,
)
from classroom.services import (
    AttendanceRegistrationService,
    AttendanceTokenService,
    ClassroomInteractionService,
    DuplicateVoteError,
    GeminiAIService,
    GitHubRepoService,
    PhotoHeadcountService,
    RosterService,
    SpreadsheetExportService,
    StudentIdentityValidator,
)
from classroom.testing import student_client

User = get_user_model()


def _make_il_id(prefix8: str) -> str:
    for check in range(10):
        candidate = f"{prefix8}{check}"
        try:
            return StudentIdentityValidator.validate_israeli_id(candidate)
        except Exception:
            continue
    raise ValueError(prefix8)


def _create_lecturer(username: str = "prof_a", password: str = "pass12345") -> User:
    return User.objects.create_user(username=username, password=password)


def _create_course_and_session(lecturer: User, code: str = "CS101") -> tuple[Course, LectureSession]:
    course = Course.objects.create(
        lecturer=lecturer,
        code=code,
        title="Software Engineering (OOP/OOD)",
        semester="2026-A",
    )
    CourseRosterEntry.objects.create(
        course=course, student_id="318920105", full_name="Dana Levi"
    )
    CourseRosterEntry.objects.create(
        course=course, student_id="318920204", full_name="Noam Cohen"
    )
    CourseRosterEntry.objects.create(
        course=course, student_id="318920303", full_name="יונתן צפניה"
    )
    session = LectureSession.objects.create(
        course=course,
        session_code=f"L_{code}",
        title="Lecture 01",
        late_cutoff_minutes=15,
    )
    return course, session


def _build_mock_zip_bytes(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for rel_path, content in files.items():
            zf.writestr(f"student-repo-main/{rel_path}", content)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# 2.1 Foundation, Auth & Roster Tests (TC-CORE-01 .. TC-CORE-03)
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_tc_core_01_multi_teacher_isolation():
    prof_a = _create_lecturer("prof_a")
    prof_b = _create_lecturer("prof_b")
    course_a, session_a = _create_course_and_session(prof_a, "CS101")
    hw_a = HomeworkAssignment.objects.create(
        course=course_a, title="HW1", prompt="Design UML"
    )

    client_b = Client()
    client_b.force_login(prof_b)

    endpoints_get = [
        f"/api/v1/sessions/{session_a.session_code}/export/csv/",
        f"/api/v1/courses/{course_a.id}/export-matrix/xlsx/",
    ]
    for url in endpoints_get:
        resp = client_b.get(url)
        assert resp.status_code == 403
        assert resp["Content-Type"] == "application/problem+json"

    endpoints_post = [
        f"/api/v1/courses/{course_a.id}/roster/import/",
        f"/api/v1/sessions/{session_a.session_code}/polls/",
        f"/api/v1/sessions/{session_a.session_code}/photo-headcount/",
        f"/api/v1/homework/{hw_a.id}/analyze/",
    ]
    for url in endpoints_post:
        resp = client_b.post(url, data=json.dumps({}), content_type="application/json")
        assert resp.status_code == 403
        assert resp["Content-Type"] == "application/problem+json"

    client_a = Client()
    client_a.force_login(prof_a)
    ok_resp = client_a.get(f"/api/v1/sessions/{session_a.session_code}/export/csv/")
    assert ok_resp.status_code == 200


@pytest.mark.django_db
def test_tc_core_02_roster_csv_xlsx_and_validation():
    prof = _create_lecturer("prof_roster")
    course = Course.objects.create(lecturer=prof, code="SE201", title="Design")
    client = Client()
    client.force_login(prof)

    # Bilingual CSV with UTF-8 BOM
    csv_text = "\ufeffStudent ID,Full Name,Email\n111222337,יונתן צפניה,y@test.edu\n444555668,Alice Smith,a@test.edu\n"
    csv_file = SimpleUploadedFile("roster.csv", csv_text.encode("utf-8"), content_type="text/csv")
    res_csv = client.post(f"/api/v1/courses/{course.id}/roster/import/", {"file": csv_file})
    assert res_csv.status_code == 200
    assert res_csv.json()["imported"] == 2

    # XLSX upload updating + inserting
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Student ID", "Full Name"])
    ws.append(["111222337", "יונתן צפניה"])
    ws.append(["777888991", "Dana Levi"])
    xlsx_buf = io.BytesIO()
    wb.save(xlsx_buf)
    xlsx_file = SimpleUploadedFile(
        "roster.xlsx",
        xlsx_buf.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    res_xlsx = client.post(f"/api/v1/courses/{course.id}/roster/import/", {"file": xlsx_file})
    assert res_xlsx.status_code == 200
    assert res_xlsx.json()["total"] == 3

    # Malformed CSV missing Full Name column -> RFC 9457 400
    bad_csv = SimpleUploadedFile("bad.csv", b"Student ID,Email\n123,x@y.com\n", content_type="text/csv")
    res_bad = client.post(f"/api/v1/courses/{course.id}/roster/import/", {"file": bad_csv})
    assert res_bad.status_code == 400
    assert res_bad["Content-Type"] == "application/problem+json"


@pytest.mark.django_db
def test_tc_core_03_student_id_and_name_required():
    prof = _create_lecturer("prof_id")
    course, session = _create_course_and_session(prof, "ID101")
    hw = HomeworkAssignment.objects.create(course=course, title="HW", prompt="Build")
    client = Client()
    token, _ = AttendanceTokenService.generate_token_and_pin(session)

    # Missing student_name on check-in
    r1 = client.post(
        f"/api/v1/sessions/{session.session_code}/checkin/",
        data=json.dumps({"student_id": "318920105", "student_name": "", "token": token}),
        content_type="application/json",
    )
    assert r1.status_code == 422

    # Missing / unidentified student_id on Q&A is blocked by student access gate (403)
    r2 = client.post(
        f"/api/v1/sessions/{session.session_code}/comments/",
        data=json.dumps({"student_id": "", "student_name": "Dana", "category": "QUESTION", "body": "Hi?"}),
        content_type="application/json",
    )
    assert r2.status_code == 403

    # Missing student_id on homework is blocked by course access gate (403)
    r3 = client.post(
        f"/api/v1/homework/{hw.id}/submit/",
        data=json.dumps({"student_id": "", "student_name": "Dana", "code_content": "print(1)"}),
        content_type="application/json",
    )
    assert r3.status_code == 403

    # Enrolled student omitting student_name still gets validation error (422)
    r3b = student_client("318920105").post(
        f"/api/v1/homework/{hw.id}/submit/",
        data=json.dumps({"student_id": "318920105", "student_name": "", "code_content": "print(1)"}),
        content_type="application/json",
    )
    assert r3b.status_code == 422

    # Valid passwordless check-in succeeds
    r4 = client.post(
        f"/api/v1/sessions/{session.session_code}/checkin/",
        data=json.dumps({"student_id": "318920105", "student_name": "Dana Levi", "token": token}),
        content_type="application/json",
    )
    assert r4.status_code == 201


# ---------------------------------------------------------------------------
# 2.2 Attendance & Photo Headcount Tests (TC-ATT-01 .. TC-ATT-05)
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_tc_att_01_rolling_15s_qr_pin_and_grace_window():
    prof = _create_lecturer("prof_tok")
    _, session = _create_course_and_session(prof, "TOK1")

    token_b100, pin_b100 = AttendanceTokenService.generate_token_and_pin(session, bucket=100)
    token_b101, _ = AttendanceTokenService.generate_token_and_pin(session, bucket=101)
    assert len(token_b100) == 12
    assert len(pin_b100) == 4 and pin_b100.isdigit()
    assert token_b100 != token_b101

    svg = AttendanceTokenService.build_qr_svg(session, "https://smartclass.test", bucket=100)
    assert "<svg" in svg

    # 1505s -> bucket 100 (same bucket)
    ok1, m1 = AttendanceTokenService.verify_token_or_pin(session, token_b100, timestamp=1505)
    ok2, m2 = AttendanceTokenService.verify_token_or_pin(session, pin_b100, timestamp=1520)  # bucket 101 grace
    # 1535s -> bucket 102 (expired for standard check-in)
    ok3, _ = AttendanceTokenService.verify_token_or_pin(session, token_b100, timestamp=1535)
    assert (ok1, m1) == (True, AttendanceRecord.CheckInMethod.QR_SCAN)
    assert (ok2, m2) == (True, AttendanceRecord.CheckInMethod.MANUAL_PIN)
    assert ok3 is False

    # End-to-end API 401 when sending expired token
    client = Client()
    expired_res = client.post(
        f"/api/v1/sessions/{session.session_code}/checkin/",
        data=json.dumps({"student_id": "318920105", "student_name": "Dana Levi", "token": "000000000000"}),
        content_type="application/json",
    )
    assert expired_res.status_code == 401

    # Projector screen prominently shows Website URL, Session Code, and 4-Digit PIN
    prof_client = Client()
    prof_client.force_login(prof)
    proj_res = prof_client.get(f"/session/{session.session_code}/projector/")
    assert proj_res.status_code == 200
    proj_html = proj_res.content.decode("utf-8")
    assert 'id="proj-site-url"' in proj_html
    assert 'id="proj-session-code"' in proj_html
    assert session.session_code in proj_html
    assert 'id="proj-pin"' in proj_html
    assert "http://testserver" in proj_html

    # Scanning QR URL pre-fills token and triggers 0-click auto check-in script
    attend_res = client.get(f"/attend/{session.session_code}/?t={token_b100}")
    assert attend_res.status_code == 200
    attend_html = attend_res.content.decode("utf-8")
    assert f'value="{token_b100}"' in attend_html
    assert "if (tokenEl.value.trim()) {\n      // A successful check-in sets the cookie itself; otherwise identify the saved ID.\n      await submitCheckIn();" in attend_html
    assert "\ninitIdentity();\n" in attend_html

    # First-time student (no saved cookies) gets an extra 15s grace window (bucket - 2) for QR scan
    ok_extra, m_extra = AttendanceTokenService.verify_token_or_pin(
        session, token_b100, timestamp=1535, extra_qr_grace=True
    )
    ok_too_late, _ = AttendanceTokenService.verify_token_or_pin(
        session, token_b100, timestamp=1550, extra_qr_grace=True
    )
    assert (ok_extra, m_extra) == (True, AttendanceRecord.CheckInMethod.QR_SCAN)
    assert ok_too_late is False

    # End-to-end first-time student flow: GET /attend/?t=... (sets first_qr cookie) ->
    # POST /identify/ (saves ID & Name cookies) -> POST /checkin/ at +35s (bucket + 2)
    from unittest.mock import patch

    first_time_client = Client()
    with patch("classroom.services.attendance_token.time.time", return_value=1505.0):
        qr_res = first_time_client.get(f"/attend/{session.session_code}/?t={token_b100}")
        assert qr_res.status_code == 200
        assert "smartclass_first_qr" in qr_res.cookies

    with patch("classroom.services.attendance_token.time.time", return_value=1535.0):
        id_res = first_time_client.post(
            f"/api/v1/sessions/{session.session_code}/identify/",
            data=json.dumps({"student_id": "318920204", "student_name": "Noam Cohen"}),
            content_type="application/json",
        )
        assert id_res.status_code == 200

        checkin_res = first_time_client.post(
            f"/api/v1/sessions/{session.session_code}/checkin/",
            data=json.dumps(
                {
                    "student_id": "318920204",
                    "student_name": "Noam Cohen",
                    "token": token_b100,
                    "first_time_login": True,
                }
            ),
            content_type="application/json",
        )
        assert checkin_res.status_code == 201
        assert checkin_res.json()["check_in_method"] == AttendanceRecord.CheckInMethod.QR_SCAN


@pytest.mark.django_db
def test_tc_att_02_roster_id_match_and_pending_queue():
    prof = _create_lecturer("prof_match")
    course, session = _create_course_and_session(prof, "MAT1")
    token, pin = AttendanceTokenService.generate_token_and_pin(session)

    # On roster (by ID even with punctuation difference) -> APPROVED
    rec1 = AttendanceRegistrationService.register_check_in(
        session, "318920105", "Dana Levi-Cohen", token
    )
    assert rec1.approval_status == AttendanceRecord.ApprovalStatus.APPROVED
    assert rec1.not_on_roster is False

    # Not on roster -> accepted as PENDING + flagged not_on_roster
    rec2 = AttendanceRegistrationService.register_check_in(
        session, "999888779", "WalkIn Student", pin
    )
    assert rec2.approval_status == AttendanceRecord.ApprovalStatus.PENDING
    assert rec2.not_on_roster is True

    rec3 = AttendanceRegistrationService.register_check_in(
        session, "999888787", "Fake Student", token
    )

    client = Client()
    client.force_login(prof)

    # Approve rec2 and add to roster
    r_app = client.patch(
        f"/api/v1/attendance/{rec2.id}/moderate/",
        data=json.dumps({"action": "approve", "add_to_roster": True}),
        content_type="application/json",
    )
    assert r_app.status_code == 200
    rec2.refresh_from_db()
    assert rec2.approval_status == AttendanceRecord.ApprovalStatus.APPROVED
    assert CourseRosterEntry.objects.filter(course=course, student_id="999888779").exists()

    # Reject off-roster rec3 -> deleted rather than kept as REJECTED
    r_rej = client.patch(
        f"/api/v1/attendance/{rec3.id}/moderate/",
        data=json.dumps({"action": "reject"}),
        content_type="application/json",
    )
    assert r_rej.status_code == 200
    assert r_rej.json()["deleted"] is True
    assert not AttendanceRecord.objects.filter(pk=rec3.id).exists()


@pytest.mark.django_db(transaction=True)
def test_tc_att_03_device_lock_and_concurrent_duplicate_checkin():
    prof = _create_lecturer("prof_lock")
    _, session = _create_course_and_session(prof, "LCK1")
    token, _ = AttendanceTokenService.generate_token_and_pin(session)

    # Device lock cookie test
    mobile = Client()
    r1 = mobile.post(
        f"/api/v1/sessions/{session.session_code}/checkin/",
        data=json.dumps({"student_id": "318920105", "student_name": "Dana Levi", "token": token}),
        content_type="application/json",
    )
    assert r1.status_code == 201
    assert AttendanceRegistrationService.DEVICE_COOKIE_NAME in r1.cookies

    r_buddy = mobile.post(
        f"/api/v1/sessions/{session.session_code}/checkin/",
        data=json.dumps({"student_id": "318920204", "student_name": "Noam Cohen", "token": token}),
        content_type="application/json",
    )
    assert r_buddy.status_code == 409
    assert r_buddy.json()["error_code"] == "DEVICE_LOCKED"

    # Concurrency race test on identical (session, student_id) across threads
    def _attempt(_idx: int) -> int:
        connections.close_all()
        try:
            AttendanceRegistrationService.register_check_in(
                session, "318920204", "Noam Cohen", token
            )
            return 201
        except Exception as exc:
            return getattr(exc, "status", 500)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(_attempt, range(20)))

    assert results.count(201) == 1
    assert results.count(409) == 19
    assert AttendanceRecord.objects.filter(session=session, student_id="318920204").count() == 1


@pytest.mark.django_db
def test_tc_att_04_late_cutoff_and_manual_toggle():
    prof = _create_lecturer("prof_late")
    _, session = _create_course_and_session(prof, "LATE1")
    t0 = session.started_at.timestamp()
    tok_early, _ = AttendanceTokenService.generate_token_and_pin(
        session, bucket=AttendanceTokenService.compute_bucket(t0 + 300)
    )
    tok_late, _ = AttendanceTokenService.generate_token_and_pin(
        session, bucket=AttendanceTokenService.compute_bucket(t0 + 1200)
    )

    rec_early = AttendanceRegistrationService.register_check_in(
        session, "318920105", "Dana Levi", tok_early, timestamp=t0 + 300
    )
    rec_late = AttendanceRegistrationService.register_check_in(
        session, "318920204", "Noam Cohen", tok_late, timestamp=t0 + 1200
    )
    assert rec_early.status == AttendanceRecord.Status.PRESENT
    assert rec_late.status == AttendanceRecord.Status.LATE

    # Manual lecturer override on student 318920303 (currently ABSENT)
    rec_man = AttendanceRegistrationService.set_manual_status(
        session, "318920303", "יונתן צפניה", AttendanceRecord.Status.PRESENT
    )
    assert rec_man.status == AttendanceRecord.Status.PRESENT
    assert rec_man.check_in_method == AttendanceRecord.CheckInMethod.LECTURER_MANUAL
    assert session.checked_in_count() == 3

    # Revert mistakenly marked student back to ABSENT via manual API + check session dashboard UI actions
    client = Client()
    client.force_login(prof)
    r_absent = client.post(
        f"/api/v1/sessions/{session.session_code}/attendance/manual/",
        data=json.dumps({"student_id": "318920303", "student_name": "יונתן צפניה", "status": "ABSENT"}),
        content_type="application/json",
    )
    assert r_absent.status_code == 200
    assert r_absent.json()["status"] == "ABSENT"
    assert session.checked_in_count() == 2
    sess_html = client.get(f"/lecturer/sessions/{session.session_code}/").content.decode("utf-8")
    assert '"ABSENT"' in sess_html and '"LATE"' in sess_html and '"PRESENT"' in sess_html


@pytest.mark.django_db
def test_tc_att_05_photo_headcount_real_onnx_and_image_purge():
    prof = _create_lecturer("prof_cv")
    _, session = _create_course_and_session(prof, "CV1")
    fixture_photo = pathlib.Path(__file__).resolve().parent / "fixtures" / "classroom_sample.jpg"
    photo_bytes = fixture_photo.read_bytes()

    client = Client()
    client.force_login(prof)
    upload = SimpleUploadedFile("class.jpg", photo_bytes, content_type="image/jpeg")
    res = client.post(f"/api/v1/sessions/{session.session_code}/photo-headcount/", {"photo": upload})
    assert res.status_code == 200
    payload = res.json()
    assert payload["detected_count"] > 0

    session.refresh_from_db()
    assert session.photo_headcount == payload["detected_count"]

    # Manual adjustment
    res_adj = client.post(
        f"/api/v1/sessions/{session.session_code}/photo-headcount/",
        data=json.dumps({"adjusted_count": 23}),
        content_type="application/json",
    )
    assert res_adj.status_code == 200
    session.refresh_from_db()
    assert session.effective_headcount() == 23
    assert session.qr_vs_photo_gap() == 23

    # Corrupt image -> 422 UNREADABLE_PHOTO
    bad_upload = SimpleUploadedFile("bad.jpg", b"not-an-image", content_type="image/jpeg")
    res_bad = client.post(f"/api/v1/sessions/{session.session_code}/photo-headcount/", {"photo": bad_upload})
    assert res_bad.status_code == 422
    assert res_bad.json()["error_code"] == "UNREADABLE_PHOTO"


# ---------------------------------------------------------------------------
# 2.3 Online & Exportable Spreadsheet Tests (TC-XLS-01 .. TC-XLS-03)
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_tc_xls_01_online_search_filter_and_inline_moderation():
    prof = _create_lecturer("prof_tbl")
    _, session = _create_course_and_session(prof, "TBL1")
    tok, _ = AttendanceTokenService.generate_token_and_pin(session)
    AttendanceRegistrationService.register_check_in(session, "318920105", "Dana Levi", tok)
    AttendanceRegistrationService.register_check_in(session, "888888880", "Guest One", tok)

    client = Client()
    client.force_login(prof)

    res_search = client.get(f"/api/v1/sessions/{session.session_code}/live-state/?q=יונתן")
    assert res_search.status_code == 200
    names = [r["student_name"] for r in res_search.json()["attendance_rows"]]
    assert names == ["יונתן צפניה"]

    res_filter = client.get(f"/api/v1/sessions/{session.session_code}/live-state/?filter=not_on_roster")
    assert [r["student_id"] for r in res_filter.json()["attendance_rows"]] == ["888888880"]


@pytest.mark.django_db
def test_tc_xls_02_per_lecture_and_course_matrix_exports():
    prof = _create_lecturer("prof_exp")
    course, s1 = _create_course_and_session(prof, "EXP1")
    s2 = LectureSession.objects.create(course=course, session_code="L_EXP2", title="Lecture 02")
    AttendanceRegistrationService.set_manual_status(s1, "318920105", "Dana Levi", "PRESENT")
    AttendanceRegistrationService.set_manual_status(s1, "318920303", "יונתן צפניה", "PRESENT")
    AttendanceRegistrationService.set_manual_status(s2, "318920105", "Dana Levi", "LATE")

    client = Client()
    client.force_login(prof)

    csv_resp = client.get(f"/api/v1/sessions/{s1.session_code}/export/csv/")
    assert csv_resp.status_code == 200
    csv_text = csv_resp.content.decode("utf-8")
    assert csv_text.startswith("\ufeff")
    assert "יונתן צפניה" in csv_text

    matrix_xlsx = client.get(f"/api/v1/courses/{course.id}/export-matrix/xlsx/")
    assert matrix_xlsx.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(matrix_xlsx.content))
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    dana_row = next(r for r in rows if r[0] == "318920105")
    assert dana_row[-1] == "100.0%"


@pytest.mark.django_db
def test_tc_xls_03_export_pending_flag_rejected_omission_and_photo_gap():
    prof = _create_lecturer("prof_gap")
    _, session = _create_course_and_session(prof, "GAP1")
    tok, _ = AttendanceTokenService.generate_token_and_pin(session)
    AttendanceRegistrationService.register_check_in(session, "318920105", "Dana Levi", tok)
    AttendanceRegistrationService.register_check_in(session, "900000001", "Pending Guest", tok)
    rej = AttendanceRegistrationService.register_check_in(session, "900000019", "Rejected Guy", tok)
    rej_id = rej.id
    res_rej = AttendanceRegistrationService.moderate_pending(rej, approve=False)
    assert res_rej is None
    assert not AttendanceRecord.objects.filter(pk=rej_id).exists()
    PhotoHeadcountService.adjust_headcount(session, 24)

    xlsx_bytes = SpreadsheetExportService.export_session_xlsx(session)
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
    ws = wb.active
    flat_text = "\n".join(str(cell) for row in ws.iter_rows(values_only=True) for cell in row if cell is not None)
    assert "Pending Approval (Not on Roster)" in flat_text
    assert "Rejected Guy" not in flat_text
    assert "Photo Headcount" in flat_text
    assert "24" in flat_text
    assert "QR vs. Photo Match Gap" in flat_text


# ---------------------------------------------------------------------------
# 2.4 Q&A & Sequential Polls Tests (TC-QA-01 .. TC-POLL-03)
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_tc_qa_01_tagged_comments_and_peer_anonymity():
    prof = _create_lecturer("prof_qa1")
    _, session = _create_course_and_session(prof, "QA1")
    ClassroomInteractionService.post_comment(
        session, "318920105", "Dana Levi", "QUESTION", "Secret question?", is_anonymous_to_peers=True
    )
    ClassroomInteractionService.post_comment(
        session, "318920204", "Noam Cohen", "SUGGESTION", "Use bigger font.", is_anonymous_to_peers=False
    )

    anon_client = Client()
    locked_data = anon_client.get(f"/api/v1/sessions/{session.session_code}/live-state/").json()
    assert locked_data["student_access"]["allowed"] is False
    assert locked_data["comments"] == []

    stu_data = student_client("318920204").get(
        f"/api/v1/sessions/{session.session_code}/live-state/"
    ).json()
    assert stu_data["student_access"]["allowed"] is True
    authors_stu = {c["body"]: c["author_display"] for c in stu_data["comments"]}
    assert authors_stu["Secret question?"] == "Anonymous Peer"
    assert "Dana Levi" not in authors_stu["Secret question?"]
    assert authors_stu["Use bigger font."] == "Noam Cohen"

    prof_client = Client()
    prof_client.force_login(prof)
    lec_data = prof_client.get(f"/api/v1/sessions/{session.session_code}/live-state/").json()
    authors_lec = {c["body"]: c["author_display"] for c in lec_data["comments"]}
    assert authors_lec["Secret question?"] == "Dana Levi (318920105)"


@pytest.mark.django_db(transaction=True)
def test_tc_qa_02_replies_resolution_pin_and_concurrent_upvotes():
    prof = _create_lecturer("prof_qa2")
    _, session = _create_course_and_session(prof, "QA2")
    comment = ClassroomInteractionService.post_comment(
        session, "318920105", "Dana Levi", "QUESTION", "Need clarification"
    )
    ClassroomInteractionService.post_reply(
        comment, "LECTURER", str(prof.id), "Prof A", "Here is the answer."
    )
    assert comment.replies.count() == 1

    prof_client = Client()
    prof_client.force_login(prof)
    prof_client.patch(
        f"/api/v1/comments/{comment.id}/moderate/",
        data=json.dumps({"action": "resolve"}),
        content_type="application/json",
    )
    prof_client.patch(
        f"/api/v1/comments/{comment.id}/moderate/",
        data=json.dumps({"action": "pin"}),
        content_type="application/json",
    )
    comment.refresh_from_db()
    assert comment.is_resolved is True
    assert comment.is_pinned is True

    def _up(idx: int) -> int:
        connections.close_all()
        val = ClassroomInteractionService.upvote_comment(
            comment.id, _make_il_id(f"81000{idx:03d}")
        )
        connections.close_all()
        return val

    with ThreadPoolExecutor(max_workers=10) as pool:
        list(pool.map(_up, range(25)))

    comment.refresh_from_db()
    assert comment.upvotes == 25
    assert CommentUpvote.objects.filter(comment=comment).count() == 25

    # Same student upvoting concurrently 5 times -> only 1 vote succeeds; rest raise DuplicateVoteError
    def _dup_up(_idx: int) -> str:
        connections.close_all()
        try:
            ClassroomInteractionService.upvote_comment(comment.id, "318920105")
            return "ok"
        except DuplicateVoteError:
            return "dup"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=5) as pool:
        dup_outcomes = list(pool.map(_dup_up, range(5)))

    assert dup_outcomes.count("ok") == 1
    assert dup_outcomes.count("dup") == 4
    comment.refresh_from_db()
    assert comment.upvotes == 26

    # HTTP duplicate upvote from the same enrolled student returns 409 and sets has_upvoted=True
    r_dup_http = student_client("318920105").post(
        f"/api/v1/comments/{comment.id}/upvote/",
        data=json.dumps({"student_id": "318920105"}),
        content_type="application/json",
    )
    assert r_dup_http.status_code == 409

    c_state_voted = student_client("318920105").get(
        f"/api/v1/sessions/{session.session_code}/live-state/?portal=student"
    ).json()["comments"][0]
    c_state_other = student_client("318920204").get(
        f"/api/v1/sessions/{session.session_code}/live-state/?portal=student"
    ).json()["comments"][0]
    assert c_state_voted["has_upvoted"] is True
    assert c_state_other["has_upvoted"] is False

    # Verify projector filters out resolved unless pinned, shows public author names & replies, and session console renders ✓, 📌, Delete
    lec_state_comment = prof_client.get(f"/api/v1/sessions/{session.session_code}/live-state/").json()["comments"][0]
    assert lec_state_comment["public_author_display"] == "Dana Levi"
    assert lec_state_comment["replies"][0]["public_author_display"]

    proj_html = prof_client.get(f"/session/{session.session_code}/projector/").content.decode("utf-8")
    assert "!c.is_resolved || c.is_pinned" in proj_html
    assert "public_author_display" in proj_html
    assert "c.replies" in proj_html
    assert "📌 Pinned" in proj_html
    assert "✓ Answered" in proj_html

    lec_html = prof_client.get(f"/lecturer/sessions/{session.session_code}/").content.decode("utf-8")
    assert "✓ Resolved" in lec_html
    assert "Delete" in lec_html

    # Delete action deletes the comment completely from DB
    r_del = prof_client.patch(
        f"/api/v1/comments/{comment.id}/moderate/",
        data=json.dumps({"action": "delete"}),
        content_type="application/json",
    )
    assert r_del.status_code == 200
    assert r_del.json()["deleted"] is True
    assert not Comment.objects.filter(pk=comment.id).exists()


@pytest.mark.django_db
def test_tc_qa_03_live_to_offline_continuity():
    prof = _create_lecturer("prof_qa3")
    _, session = _create_course_and_session(prof, "QA3")
    c_client = student_client("318920105")
    prof_client = Client()
    prof_client.force_login(prof)

    live_state = c_client.get(f"/api/v1/sessions/{session.session_code}/live-state/").json()
    assert live_state["qa_mode"] == "LIVE"

    post_live = c_client.post(
        f"/api/v1/sessions/{session.session_code}/comments/",
        data=json.dumps({"student_id": "318920105", "student_name": "Dana Levi", "category": "QUESTION", "body": "Live class question?"}),
        content_type="application/json",
    )
    assert post_live.status_code == 201
    assert post_live.json()["session_mode"] == "LIVE"

    session.close_session()
    offline_state = c_client.get(f"/api/v1/sessions/{session.session_code}/live-state/").json()
    assert offline_state["qa_mode"] == "OFFLINE"

    post_after = c_client.post(
        f"/api/v1/sessions/{session.session_code}/comments/",
        data=json.dumps({"student_id": "318920105", "student_name": "Dana Levi", "category": "QUESTION", "body": "Async HW question?"}),
        content_type="application/json",
    )
    assert post_after.status_code == 201
    assert post_after.json()["session_mode"] == "OFFLINE"

    # Lecturer sees original submission timestamp & LIVE/OFFLINE mode even after session closes
    lec_comments = {
        c["body"]: c
        for c in prof_client.get(f"/api/v1/sessions/{session.session_code}/live-state/").json()["comments"]
    }
    assert lec_comments["Live class question?"]["submitted_session_mode"] == "LIVE"
    assert lec_comments["Live class question?"]["submitted_at_display"]
    assert lec_comments["Async HW question?"]["submitted_session_mode"] == "OFFLINE"
    assert lec_comments["Async HW question?"]["submitted_at_display"]

    # Student live-state does NOT expose lecturer-only submission metadata
    stu_comments = {
        c["body"]: c
        for c in c_client.get(
            f"/api/v1/sessions/{session.session_code}/live-state/?portal=student"
        ).json()["comments"]
    }
    for sc in stu_comments.values():
        assert "submitted_at_display" not in sc
        assert "submitted_session_mode" not in sc
        assert "created_at" not in sc

    # Lecturer Q&A Moderation ordering: pinned (in pin order) first, then newest -> oldest regardless of upvotes
    c_old_upvoted = ClassroomInteractionService.post_comment(
        session, "318920105", "Dana Levi", "QUESTION", "Older high-vote question"
    )
    Comment.objects.filter(pk=c_old_upvoted.pk).update(upvotes=20)
    c_pin_first = ClassroomInteractionService.post_comment(
        session, "318920105", "Dana Levi", "QUESTION", "Pinned first"
    )
    c_mid = ClassroomInteractionService.post_comment(
        session, "318920105", "Dana Levi", "QUESTION", "Middle unpinned"
    )
    c_pin_second = ClassroomInteractionService.post_comment(
        session, "318920105", "Dana Levi", "QUESTION", "Pinned second"
    )
    c_newest = ClassroomInteractionService.post_comment(
        session, "318920105", "Dana Levi", "QUESTION", "Newest unpinned"
    )

    # Pin c_pin_first (older) first, then c_pin_second (newer), so order reflects pin order (pinned_at asc)
    prof_client.patch(
        f"/api/v1/comments/{c_pin_first.id}/moderate/",
        data=json.dumps({"action": "pin"}),
        content_type="application/json",
    )
    prof_client.patch(
        f"/api/v1/comments/{c_pin_second.id}/moderate/",
        data=json.dumps({"action": "pin"}),
        content_type="application/json",
    )

    lec_order = [
        c["body"]
        for c in prof_client.get(f"/api/v1/sessions/{session.session_code}/live-state/").json()["comments"]
    ]
    assert lec_order == [
        "Pinned first",
        "Pinned second",
        "Newest unpinned",
        "Middle unpinned",
        "Older high-vote question",
        "Async HW question?",
        "Live class question?",
    ]


@pytest.mark.django_db
def test_tc_poll_01_presets_and_custom_survey_validation():
    prof = _create_lecturer("prof_pol1")
    _, session = _create_course_and_session(prof, "POL1")
    client = Client()
    client.force_login(prof)

    r_preset = client.post(
        f"/api/v1/sessions/{session.session_code}/polls/",
        data=json.dumps({"preset_type": "UNDERSTANDING"}),
        content_type="application/json",
    )
    assert r_preset.status_code == 201
    assert len(r_preset.json()["options"]) == 4

    # 1 option works
    r_one = client.post(
        f"/api/v1/sessions/{session.session_code}/polls/",
        data=json.dumps({"preset_type": "CUSTOM", "question": "Ready?", "options": ["Yes"]}),
        content_type="application/json",
    )
    assert r_one.status_code == 201
    assert [o["label"] for o in r_one.json()["options"]] == ["Yes"]

    # 6 fields with blanks/None -> empty fields stripped cleanly, students only see non-empty options
    r_mixed = client.post(
        f"/api/v1/sessions/{session.session_code}/polls/",
        data=json.dumps(
            {
                "preset_type": "CUSTOM",
                "question": "Pick topic",
                "options": ["Opt A", "", "Opt B", "   ", "Opt C", None],
            }
        ),
        content_type="application/json",
    )
    assert r_mixed.status_code == 201
    assert [o["label"] for o in r_mixed.json()["options"]] == ["Opt A", "Opt B", "Opt C"]
    stu_state = student_client("318920105").get(
        f"/api/v1/sessions/{session.session_code}/live-state/"
    ).json()
    assert [o["label"] for o in stu_state["active_poll"]["options"]] == ["Opt A", "Opt B", "Opt C"]

    # 6 non-empty options works
    r_six = client.post(
        f"/api/v1/sessions/{session.session_code}/polls/",
        data=json.dumps(
            {
                "preset_type": "CUSTOM",
                "question": "All six?",
                "options": ["1", "2", "3", "4", "5", "6"],
            }
        ),
        content_type="application/json",
    )
    assert r_six.status_code == 201
    assert len(r_six.json()["options"]) == 6

    # 0 non-empty options -> 422
    r_bad0 = client.post(
        f"/api/v1/sessions/{session.session_code}/polls/",
        data=json.dumps({"preset_type": "CUSTOM", "question": "Empty?", "options": ["", "  "]}),
        content_type="application/json",
    )
    assert r_bad0.status_code == 422

    # 7 non-empty options -> 422
    r_bad7 = client.post(
        f"/api/v1/sessions/{session.session_code}/polls/",
        data=json.dumps(
            {
                "preset_type": "CUSTOM",
                "question": "Too many?",
                "options": ["1", "2", "3", "4", "5", "6", "7"],
            }
        ),
        content_type="application/json",
    )
    assert r_bad7.status_code == 422

    # UI renders 1-6 option count selector & dynamic inputs container instead of textarea
    sess_html = client.get(f"/lecturer/sessions/{session.session_code}/").content.decode("utf-8")
    assert 'id="poll-opt-count"' in sess_html
    assert 'id="poll-opt-inputs"' in sess_html
    assert 'id="poll-opts"' not in sess_html


@pytest.mark.django_db
def test_tc_poll_02_single_active_poll_and_history():
    prof = _create_lecturer("prof_pol2")
    _, session = _create_course_and_session(prof, "POL2")
    p1 = ClassroomInteractionService.launch_poll(session, preset_type="YESNO", question="Clear?")
    p2 = ClassroomInteractionService.launch_poll(session, preset_type="PACE")
    p1.refresh_from_db()
    assert p1.is_active is False
    assert p2.is_active is True

    state = student_client("318920105").get(
        f"/api/v1/sessions/{session.session_code}/live-state/"
    ).json()
    assert state["active_poll"]["id"] == p2.id
    assert [hp["id"] for hp in state["poll_history"]] == [p1.id]


@pytest.mark.django_db
def test_tc_poll_03_blind_pre_vote_and_single_vote_enforcement():
    prof = _create_lecturer("prof_pol3")
    _, session = _create_course_and_session(prof, "POL3")
    poll = ClassroomInteractionService.launch_poll(session, preset_type="YESNO", question="Ready?")
    yes_opt = poll.options.first()
    stu_client = student_client("318920105")

    # Before voting: tallies hidden
    pre = stu_client.get(f"/api/v1/sessions/{session.session_code}/live-state/?student_id=318920105").json()
    assert pre["active_poll"]["results_visible"] is False
    assert pre["active_poll"]["options"][0]["vote_count"] is None

    # Vote succeeds and unlocks results
    v1 = stu_client.post(
        f"/api/v1/polls/{poll.id}/vote/",
        data=json.dumps({"student_id": "318920105", "option_id": yes_opt.id}),
        content_type="application/json",
    )
    assert v1.status_code == 201
    assert v1.json()["results_visible"] is True
    assert v1.json()["options"][0]["percentage"] == 100.0

    # Duplicate vote rejected with 409
    v2 = stu_client.post(
        f"/api/v1/polls/{poll.id}/vote/",
        data=json.dumps({"student_id": "318920105", "option_id": yes_opt.id}),
        content_type="application/json",
    )
    assert v2.status_code == 409
    assert PollVote.objects.filter(poll=poll, student_id="318920105").count() == 1


# ---------------------------------------------------------------------------
# 2.5 Gemini AI Tests (TC-AI-SUM-01 .. TC-AI-HW-03)
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_tc_ai_sum_01_and_02_gemini_multi_format_temp_purge_and_503(settings):
    prof = _create_lecturer("prof_ai1")
    _, session = _create_course_and_session(prof, "AI1")
    client = Client()
    client.force_login(prof)

    # 1. Fail-fast 503 when GEMINI_API_KEY is unset (verifying zero mock fallback)
    settings.GEMINI_API_KEY = ""
    res_503 = client.post(
        f"/api/v1/sessions/{session.session_code}/summary/draft/",
        data=json.dumps({"transcript": "Sample transcript text"}),
        content_type="application/json",
    )
    assert res_503.status_code == 503
    assert res_503.json()["error_code"] == "GEMINI_UNAVAILABLE"

    # 2. Success with mocked google-genai client on .mp4 upload & temp purge
    settings.GEMINI_API_KEY = "test-gemini-key"
    mock_json = json.dumps(
        {
            "executive_summary": "Covered OOP architecture and PostgreSQL ACID.",
            "key_concepts": ["Single Responsibility", "UniqueConstraint"],
            "topic_timeline": ["00:00 Intro", "15:00 Design Patterns"],
            "action_items": ["Review EDD diagrams"],
            "teaching_review": {
                "overall_assessment": "Clear structure with strong database examples.",
                "what_went_well": ["Connected OOP design directly to SQL constraints."],
                "areas_for_improvement": ["Pacing was fast during the migration demo."],
                "actionable_recommendations": ["Pause for a quick poll after ACID examples."],
            },
        }
    )
    mock_client = MagicMock()
    mock_client.files.upload.return_value = SimpleNamespace(name="files/temp123")
    mock_client.models.generate_content.return_value = SimpleNamespace(text=mock_json)

    with patch("classroom.services.gemini_ai.GeminiAIService._get_client", return_value=mock_client):
        mp4_file = SimpleUploadedFile("lecture.mp4", b"fake-mp4-binary", content_type="video/mp4")
        res_ok = client.post(
            f"/api/v1/sessions/{session.session_code}/summary/draft/",
            {"file": mp4_file},
        )
    assert res_ok.status_code == 200
    assert res_ok.json()["summary_status"] == "DRAFT"
    assert len(list(pathlib.Path(tempfile.gettempdir()).glob("smartclass_media_*"))) == 0


@pytest.mark.django_db
def test_tc_ai_sum_03_draft_publish_visibility_gate(settings):
    prof = _create_lecturer("prof_ai2")
    _, session = _create_course_and_session(prof, "AI2")
    settings.GEMINI_API_KEY = "test-key"

    mock_json = json.dumps(
        {
            "executive_summary": "Initial draft summary",
            "key_concepts": ["KISS"],
            "topic_timeline": ["00:00 Start"],
            "action_items": ["Read docs"],
            "teaching_review": {
                "overall_assessment": "Solid intro lecture with clear definitions.",
                "what_went_well": ["Started with a concrete problem statement."],
                "areas_for_improvement": ["Skipped a live code walkthrough at the end."],
                "actionable_recommendations": ["Add a 5-minute worked example next class."],
            },
        }
    )
    mock_client = MagicMock()
    mock_client.models.generate_content.return_value = SimpleNamespace(text=mock_json)

    prof_client = Client()
    prof_client.force_login(prof)
    with patch("classroom.services.gemini_ai.GeminiAIService._get_client", return_value=mock_client):
        prof_client.post(
            f"/api/v1/sessions/{session.session_code}/summary/draft/",
            data=json.dumps({"transcript": "Lecture text"}),
            content_type="application/json",
        )

    # Hidden from student while DRAFT
    stu_before = student_client("318920105").get(
        f"/api/v1/sessions/{session.session_code}/live-state/"
    ).json()
    assert stu_before["summary_status"] == "DRAFT"
    assert stu_before["published_summary"] is None

    # Lecturer edits & publishes
    edited = {
        "executive_summary": "Edited final summary",
        "key_concepts": ["KISS", "SOLID"],
        "topic_timeline": ["00:00 Start"],
        "action_items": ["Complete Ex2"],
    }
    res_pub = prof_client.post(
        f"/api/v1/sessions/{session.session_code}/summary/publish/",
        data=json.dumps({"video_summary_draft": edited}),
        content_type="application/json",
    )
    assert res_pub.status_code == 200

    stu_after = student_client("318920105").get(
        f"/api/v1/sessions/{session.session_code}/live-state/"
    ).json()
    assert stu_after["summary_status"] == "PUBLISHED"
    assert stu_after["published_summary"]["executive_summary"] == "Edited final summary"

    # Lecturer deletes summary for both lecturer and students
    res_del = prof_client.post(f"/api/v1/sessions/{session.session_code}/summary/delete/")
    assert res_del.status_code == 200
    assert res_del.json()["summary_status"] == "NONE"

    stu_deleted = student_client("318920105").get(
        f"/api/v1/sessions/{session.session_code}/live-state/"
    ).json()
    assert stu_deleted["summary_status"] == "NONE"
    assert stu_deleted["published_summary"] is None

    lec_deleted = prof_client.get(f"/api/v1/sessions/{session.session_code}/live-state/").json()
    assert lec_deleted["summary_status"] == "NONE"
    assert lec_deleted["draft_summary"] is None
    assert lec_deleted["published_summary"] is None


@pytest.mark.django_db
def test_tc_ai_sum_04_private_teaching_review_and_student_isolation(settings):
    prof = _create_lecturer("prof_ai4")
    course, session = _create_course_and_session(prof, "AI4")
    settings.GEMINI_API_KEY = "test-key"

    critique_marker = "SECRET_CRITIQUE_RUSHED_PACING"
    mock_json = json.dumps(
        {
            "executive_summary": "Student material summary body.",
            "key_concepts": ["Index — Fast lookup"],
            "topic_timeline": ["00:00 Intro"],
            "action_items": ["Do lab 1"],
            "teaching_review": {
                "overall_assessment": f"Good clarity overall, but {critique_marker}.",
                "what_went_well": ["Clear B-tree diagram."],
                "areas_for_improvement": [f"Transitions were abrupt ({critique_marker})."],
                "actionable_recommendations": ["Leave 3 minutes for Q&A before ending."],
            },
        }
    )
    mock_client = MagicMock()
    mock_client.models.generate_content.return_value = SimpleNamespace(text=mock_json)

    prof_client = Client()
    prof_client.force_login(prof)
    with patch("classroom.services.gemini_ai.GeminiAIService._get_client", return_value=mock_client):
        res_draft = prof_client.post(
            f"/api/v1/sessions/{session.session_code}/summary/draft/",
            data=json.dumps({"transcript": "Database indexes lecture"}),
            content_type="application/json",
        )
    assert res_draft.status_code == 200
    draft_body = res_draft.json()
    assert draft_body["teaching_review"]["overall_assessment"].endswith(f"{critique_marker}.")
    assert set(draft_body["video_summary_draft"].keys()) == {
        "executive_summary",
        "key_concepts",
        "topic_timeline",
        "action_items",
    }

    # Publish student summary -> teaching_review stays for lecturer, never leaks to students
    res_pub = prof_client.post(
        f"/api/v1/sessions/{session.session_code}/summary/publish/",
        data=json.dumps({"video_summary_draft": draft_body["video_summary_draft"]}),
        content_type="application/json",
    )
    assert res_pub.status_code == 200
    pub_json = res_pub.json()
    assert "teaching_review" not in pub_json["video_summary_published"]

    lec_state = prof_client.get(f"/api/v1/sessions/{session.session_code}/live-state/").json()
    assert lec_state["teaching_review"]["areas_for_improvement"] == [
        f"Transitions were abrupt ({critique_marker})."
    ]

    stu_res = student_client("318920105").get(
        f"/api/v1/sessions/{session.session_code}/live-state/"
    )
    assert stu_res.status_code == 200
    stu_raw = stu_res.content.decode("utf-8")
    assert "teaching_review" not in stu_res.json()
    assert critique_marker not in stu_raw

    # Student HTML pages never contain teaching_review
    stu_portal = Client().get(f"/s/{session.session_code}/")
    assert stu_portal.status_code == 200
    assert critique_marker not in stu_portal.content.decode("utf-8")

    stu_course = Client()
    stu_course.post("/student/", {"student_id": "318920105"})
    course_page = stu_course.get(f"/student/courses/{course.id}/")
    assert course_page.status_code == 200
    course_html = course_page.content.decode("utf-8")
    assert f"/s/{session.session_code}/?tab=summary" in course_html
    assert stu_res.json()["published_summary"]["executive_summary"] == "Student material summary body."
    assert critique_marker not in course_html

    # Deleting summary clears teaching_review as well
    res_del = prof_client.post(f"/api/v1/sessions/{session.session_code}/summary/delete/")
    assert res_del.status_code == 200
    assert res_del.json()["teaching_review"] is None
    session.refresh_from_db()
    assert session.teaching_review is None


@pytest.mark.django_db
def test_tc_ai_hw_01_dual_submission_and_github_filter():
    prof = _create_lecturer("prof_hw1")
    course, _ = _create_course_and_session(prof, "HW1")
    hw = HomeworkAssignment.objects.create(course=course, title="OOP HW", prompt="Build services")

    stu_client = student_client("318920105")
    r_git = stu_client.post(
        f"/api/v1/homework/{hw.id}/submit/",
        data=json.dumps(
            {
                "student_id": "318920105",
                "student_name": "Dana Levi",
                "github_url": "https://github.com/student/good-repo",
            }
        ),
        content_type="application/json",
    )
    assert r_git.status_code == 201

    r_txt = student_client("318920204").post(
        f"/api/v1/homework/{hw.id}/submit/",
        data=json.dumps(
            {
                "student_id": "318920204",
                "student_name": "Noam Cohen",
                "code_content": "class Service:\n    pass\n",
            }
        ),
        content_type="application/json",
    )
    assert r_txt.status_code == 201

    zip_bytes = _build_mock_zip_bytes(
        {
            "main.py": b"print('hello world')",
            "node_modules/pkg/index.js": b"ignored vendor",
            "assets/logo.png": b"\x89PNG\r\n\x1a\n\x00binary",
        }
    )
    meta_200 = SimpleNamespace(status_code=200, json=lambda: {"default_branch": "main"})
    zip_200 = SimpleNamespace(status_code=200, content=zip_bytes)
    meta_404 = SimpleNamespace(status_code=404, json=lambda: {})

    with patch("classroom.services.github_repo.httpx.Client") as mock_http:
        inst = mock_http.return_value.__enter__.return_value
        inst.get.side_effect = [meta_200, zip_200, meta_404]
        sources = GitHubRepoService.fetch_public_repo_sources("https://github.com/student/good-repo")
        assert "main.py" in sources
        assert "node_modules" not in sources
        assert "logo.png" not in sources

        with pytest.raises(Exception) as exc_info:
            GitHubRepoService.fetch_public_repo_sources("https://github.com/student/missing-repo")
        assert exc_info.value.status == 404


@pytest.mark.django_db
def test_tc_ai_hw_02_and_03_batch_0_to_100_grading_and_privacy_isolation(settings):
    prof = _create_lecturer("prof_hw2")
    course, _ = _create_course_and_session(prof, "HW2")
    hw = HomeworkAssignment.objects.create(course=course, title="Final OOP", prompt="Design modular API")

    HomeworkSubmission.objects.create(
        assignment=hw,
        student_id="318920105",
        student_name="Dana Levi",
        submission_type=HomeworkSubmission.SubmissionType.GITHUB_URL,
        github_url="https://github.com/dana/oop-solution",
    )
    HomeworkSubmission.objects.create(
        assignment=hw,
        student_id="318920204",
        student_name="Noam Cohen",
        submission_type=HomeworkSubmission.SubmissionType.FILE_OR_TEXT,
        code_content="def f(): return 1",
    )

    settings.GEMINI_API_KEY = "test-key"
    mock_batch_json = json.dumps(
        {
            "cohort_summary": "Strong service separation across top quartile; minor error-handling gaps.",
            "reviews": [
                {
                    "student_label": "S1",
                    "score": 92,
                    "qualitative_feedback": "Excellent layered OOP architecture with clear tests.",
                    "anonymized_peer_insight": "Your separation of concerns placed in the top 25% of the cohort.",
                },
                {
                    "student_label": "S2",
                    "score": 68,
                    "qualitative_feedback": "Functional baseline, but missing domain classes and validation.",
                    "anonymized_peer_insight": "70% of the cohort included dedicated validation helpers.",
                },
            ],
        }
    )
    mock_client = MagicMock()
    mock_client.models.generate_content.return_value = SimpleNamespace(text=mock_batch_json)

    prof_client = Client()
    prof_client.force_login(prof)
    with patch(
        "classroom.services.github_repo.GitHubRepoService.fetch_public_repo_sources",
        return_value="=== FILE: app.py ===\nclass CleanService: pass\n",
    ), patch("classroom.services.gemini_ai.GeminiAIService._get_client", return_value=mock_client):
        res_batch = prof_client.post(f"/api/v1/homework/{hw.id}/analyze/")

    assert res_batch.status_code == 200
    batch_data = res_batch.json()
    assert batch_data["cohort_summary"]["average_score"] == 80.0
    assert len(batch_data["submissions"]) == 2

    # Privacy isolation: Dana's review contains ZERO trace of Noam or Noam's code/score
    res_dana = student_client("318920105").get(f"/api/v1/homework/{hw.id}/my-review/?student_id=318920105")
    assert res_dana.status_code == 200
    body_text = res_dana.content.decode("utf-8")
    dana_json = res_dana.json()
    assert dana_json["score"] == 92
    assert "Noam Cohen" not in body_text
    assert "318920204" not in body_text
    assert "68" not in body_text


@pytest.mark.django_db
def test_tc_ai_hw_05_prompt_contains_rubric_and_shared_mistake_rules(settings):
    prof = _create_lecturer("prof_hw5")
    course, _ = _create_course_and_session(prof, "HW5")
    hw = HomeworkAssignment.objects.create(
        course=course, title="Algorithms Ex1", prompt="Solve Q1 and Q2."
    )
    for sid, name in (("318920105", "Dana Levi"), ("318920204", "Noam Cohen")):
        HomeworkSubmission.objects.create(
            assignment=hw,
            student_id=sid,
            student_name=name,
            submission_type=HomeworkSubmission.SubmissionType.FILE_OR_TEXT,
            code_content="def f(x): return x",
        )

    settings.GEMINI_API_KEY = "test-key"
    mock_json = json.dumps(
        {
            "cohort_summary": "Both students made the same mistake on Q2.",
            "reviews": [
                {
                    "student_label": "S1",
                    "score": 70,
                    "qualitative_feedback": "Q2 wrong.",
                    "anonymized_peer_insight": "Around the class average.",
                },
                {
                    "student_label": "S2",
                    "score": 70,
                    "qualitative_feedback": "Q2 wrong.",
                    "anonymized_peer_insight": "Around the class average.",
                },
            ],
        }
    )
    mock_client = MagicMock()
    mock_client.models.generate_content.return_value = SimpleNamespace(text=mock_json)

    with patch(
        "classroom.services.gemini_ai.GeminiAIService._get_client",
        return_value=mock_client,
    ):
        GeminiAIService.run_batch_homework_review(hw)

    sent = mock_client.models.generate_content.call_args.kwargs["contents"]
    sent_text = sent if isinstance(sent, str) else " ".join(str(p) for p in sent)

    # Rubric derivation for assignments without explicit grading instructions
    assert "derive a clear, structured 100-point grading rubric" in sent_text
    assert "apply that exact same rubric to grade every student" in sent_text
    # Shared-mistake (class-level) rules
    assert "2 or more submissions in this batch actually made that mistake" in sent_text
    assert "individual mistake/gap rather than claiming classmates made it" in sent_text
    assert "shared class-wide mistakes vs. individual strengths/gaps" in sent_text
    # Privacy rule and cohort summary instruction
    assert "ZERO classmate names, student IDs, or repository URLs" in sent_text
    assert "common shared mistakes per part in cohort_summary" in sent_text
    # Both submissions are in the same batch prompt
    assert "SUBMISSION S1 " in sent_text
    assert "SUBMISSION S2 " in sent_text
    assert "318920105" not in sent_text
    assert "318920204" not in sent_text


@pytest.mark.django_db
@pytest.mark.skipif(
    os.environ.get("RUN_LIVE_GEMINI") != "1" or not os.environ.get("GEMINI_API_KEY"),
    reason="Opt-in live Gemini smoke test (set RUN_LIVE_GEMINI=1 and GEMINI_API_KEY).",
)
def test_live_gemini_batch_review_shared_vs_individual_mistakes(settings, capsys):
    settings.GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
    prof = _create_lecturer("prof_live")
    course, _ = _create_course_and_session(prof, "LIVE1")
    hw = HomeworkAssignment.objects.create(
        course=course,
        title="Python Basics",
        prompt=(
            "Q1: write add(a, b) returning a+b. "
            "Q2: write reverse(s) returning the string reversed. "
            "Q3: write is_palindrome(s) returning True if s reads the same backwards."
        ),
    )
    good_q1 = "def add(a, b):\n    return a + b\n"
    good_q3 = "def is_palindrome(s):\n    return s == s[::-1]\n"
    bad_q2 = "def reverse(s):\n    return s  # wrong: returns input unchanged\n"
    good_q2 = "def reverse(s):\n    return s[::-1]\n"
    bad_q3 = "def is_palindrome(s):\n    return False  # wrong: always False\n"
    students = {
        "318920105": ("Dana Levi", good_q1 + bad_q2 + good_q3),
        "318920204": ("Noam Cohen", good_q1 + bad_q2 + good_q3),
        "111222333": ("Yael Katz", good_q1 + good_q2 + bad_q3),
    }
    for sid, (name, code) in students.items():
        HomeworkSubmission.objects.create(
            assignment=hw,
            student_id=sid,
            student_name=name,
            submission_type=HomeworkSubmission.SubmissionType.FILE_OR_TEXT,
            code_content=code,
        )

    GeminiAIService.run_batch_homework_review(hw)

    subs = {s.student_id: s for s in hw.submissions.all()}
    with capsys.disabled():
        for sid, s in subs.items():
            print(f"\n[LIVE] {sid} score={s.score}\n  feedback: {s.qualitative_feedback}\n  peer: {s.anonymized_peer_insight}")
        print(f"\n[LIVE] cohort_summary: {hw.cohort_summary}")

    assert len(subs) == 3
    for s in subs.values():
        assert isinstance(s.score, int) and 0 <= s.score <= 100
        assert s.qualitative_feedback.strip()
        for other_name in ("Dana", "Noam", "Yael", "318920105", "318920204", "111222333"):
            assert other_name not in s.anonymized_peer_insight
    hw.refresh_from_db()
    assert hw.cohort_summary["evaluated_count"] == 3


def _assert_live_summary_draft(session, draft, label, elapsed, capsys):
    session.refresh_from_db()
    review = session.teaching_review
    with capsys.disabled():
        print(f"\n[LIVE-SUMMARY:{label}] latency={elapsed:.2f}s")
        print(f"  executive_summary: {draft['executive_summary']}")
        print(f"  key_concepts: {draft['key_concepts']}")
        print(f"  topic_timeline: {draft['topic_timeline']}")
        print(f"  action_items: {draft['action_items']}")
        print(f"  teaching_review: {json.dumps(review, indent=2)}")
    assert draft["executive_summary"].strip()
    assert draft["key_concepts"] and draft["topic_timeline"] and draft["action_items"]
    assert "index" in json.dumps(draft).lower()
    assert session.summary_status == LectureSession.SummaryStatus.DRAFT
    assert isinstance(review, dict)
    assert review["overall_assessment"].strip()
    assert review["what_went_well"] and review["areas_for_improvement"] and review["actionable_recommendations"]
    assert len(list(pathlib.Path(tempfile.gettempdir()).glob("smartclass_media_*"))) == 0
    published = GeminiAIService.publish_session_summary(session)
    assert published.summary_status == LectureSession.SummaryStatus.PUBLISHED
    assert set(published.video_summary_published.keys()) == {
        "executive_summary",
        "key_concepts",
        "topic_timeline",
        "action_items",
    }


@pytest.mark.django_db
@pytest.mark.skipif(
    os.environ.get("RUN_LIVE_GEMINI") != "1"
    or not os.environ.get("GEMINI_API_KEY")
    or not os.environ.get("LIVE_LECTURE_VTT"),
    reason="Opt-in live Gemini test (RUN_LIVE_GEMINI=1, GEMINI_API_KEY, LIVE_LECTURE_VTT=<path>).",
)
def test_live_gemini_summary_from_vtt_transcript(settings, capsys):
    import time

    settings.GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
    prof = _create_lecturer("prof_live_vtt")
    _, session = _create_course_and_session(prof, "LIVEVTT")
    vtt_bytes = pathlib.Path(os.environ["LIVE_LECTURE_VTT"]).read_bytes()
    upload = SimpleUploadedFile("lecture.vtt", vtt_bytes, content_type="text/vtt")
    started = time.perf_counter()
    draft = GeminiAIService.generate_session_summary_draft(session, uploaded_file=upload)
    _assert_live_summary_draft(session, draft, "VTT", time.perf_counter() - started, capsys)


@pytest.mark.django_db
@pytest.mark.skipif(
    os.environ.get("RUN_LIVE_GEMINI") != "1"
    or not os.environ.get("GEMINI_API_KEY")
    or not os.environ.get("LIVE_LECTURE_AUDIO"),
    reason="Opt-in live Gemini test (RUN_LIVE_GEMINI=1, GEMINI_API_KEY, LIVE_LECTURE_AUDIO=<path .m4a>).",
)
def test_live_gemini_summary_from_audio_upload(settings, capsys):
    import time

    settings.GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
    prof = _create_lecturer("prof_live_audio")
    _, session = _create_course_and_session(prof, "LIVEAUD")
    audio_bytes = pathlib.Path(os.environ["LIVE_LECTURE_AUDIO"]).read_bytes()
    upload = SimpleUploadedFile("lecture.m4a", audio_bytes, content_type="audio/mp4")
    started = time.perf_counter()
    draft = GeminiAIService.generate_session_summary_draft(session, uploaded_file=upload)
    _assert_live_summary_draft(session, draft, "M4A", time.perf_counter() - started, capsys)


# ---------------------------------------------------------------------------
# 2.6 Non-Functional Verification (TC-NFR-01 .. TC-NFR-02)
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_tc_nfr_01_concurrency_burst_and_bilingual_utf8():
    prof = _create_lecturer("prof_nfr1")
    _, session = _create_course_and_session(prof, "NFR1")
    tok, _ = AttendanceTokenService.generate_token_and_pin(session)
    poll = ClassroomInteractionService.launch_poll(session, preset_type="ABCD")
    opt_a = poll.options.first()

    def _checkin_and_vote(idx: int) -> tuple[int, int]:
        connections.close_all()
        sid = _make_il_id(f"91000{idx:03d}")
        heb = "אבגדהוזחטיכלמנסעפצקרשת"
        name = f"סטודנט {heb[idx % len(heb)]}{heb[(idx // len(heb)) % len(heb)]}"
        try:
            AttendanceRegistrationService.register_check_in(
                session, sid, name, tok
            )
            r_c = 201
        except Exception:
            r_c = 409
        try:
            ClassroomInteractionService.cast_vote(poll, opt_a.id, sid)
            r_v = 201
        except Exception:
            r_v = 409
        connections.close_all()
        return r_c, r_v

    with ThreadPoolExecutor(max_workers=12) as pool:
        outcomes = list(pool.map(_checkin_and_vote, range(40)))

    assert sum(1 for c, _ in outcomes if c == 201) == 40
    assert sum(1 for _, v in outcomes if v == 201) == 40
    opt_a.refresh_from_db()
    assert opt_a.vote_count == 40


@pytest.mark.django_db
def test_tc_nfr_02_rfc9457_errors_and_healthz():
    client = Client()
    hz = client.get("/healthz/")
    assert hz.status_code == 200
    assert hz.json()["database"] == "postgresql"

    err = client.get("/api/v1/sessions/NOPE99/live-state/")
    assert err.status_code == 404
    assert err["Content-Type"] == "application/problem+json"
    body = err.json()
    for key in ("type", "title", "status", "detail", "error_code"):
        assert key in body


@pytest.mark.django_db
def test_home_hides_live_sessions_and_joins_by_code_only():
    prof = _create_lecturer("prof_home")
    _, session = _create_course_and_session(prof, "SECR1")

    client = Client()
    home_resp = client.get("/")
    assert home_resp.status_code == 200
    html = home_resp.content.decode("utf-8")
    assert session.session_code not in html
    assert session.title not in html

    bad_post = client.post("/", {"session_code": "WRONG99"})
    assert bad_post.status_code == 200
    assert "was not found" in bad_post.content.decode("utf-8")

    ok_post = client.post("/", {"session_code": session.session_code.lower()})
    assert ok_post.status_code == 302
    assert ok_post["Location"] == f"/s/{session.session_code}/"


@pytest.mark.django_db
def test_teacher_self_registration_disabled():
    client = Client()
    assert "/accounts/register/" not in client.get("/").content.decode("utf-8")
    login_html = client.get("/accounts/login/").content.decode("utf-8")
    assert "/accounts/register/" not in login_html
    assert "Use Demo Account" not in login_html
    assert "fill-demo-btn" not in login_html
    assert "smartclass2026" not in login_html

    before = User.objects.count()
    assert client.get("/accounts/register/").status_code == 403
    assert client.post("/accounts/register/", {"username": "rogue", "password": "Password123!"}).status_code == 403
    assert User.objects.count() == before
    assert client.get("/admin/").status_code == 404
    assert client.get("/management-dashboard/login/").status_code == 200


@pytest.mark.django_db
def test_new_course_starts_empty_duplicate_rejected_and_manual_roster_crud():
    prof = _create_lecturer("prof_roster_crud")
    other = _create_lecturer("other_roster_crud")
    client = Client()
    client.force_login(prof)

    # 1. Creating a brand-new course starts with 0 students
    res_new = client.post(
        "/lecturer/",
        {"code": "SE201", "title": "Software Architecture", "semester": "2026-A"},
    )
    assert res_new.status_code == 302
    course = Course.objects.get(lecturer=prof, code="SE201", semester="2026-A")
    assert course.roster_count() == 0

    # 2. Duplicate (code, semester) shows validation error instead of silently hijacking
    res_dup = client.post(
        "/lecturer/",
        {"code": "SE201", "title": "Different Title", "semester": "2026-A"},
    )
    assert res_dup.status_code == 200
    assert "already exists" in res_dup.content.decode("utf-8")

    # 3. Manual Add (POST), duplicate ID -> 409, Edit (PATCH), Search (GET), Delete (DELETE), Clear
    r_add = client.post(
        f"/api/v1/courses/{course.id}/roster/",
        data=json.dumps({"student_id": "201112224", "full_name": "נועה כהן", "email": "noa@uni.edu"}),
        content_type="application/json",
    )
    assert r_add.status_code == 201
    entry_id = r_add.json()["entry"]["id"]
    assert r_add.json()["entry"]["added_via"] == "MANUAL_ENTRY"
    assert r_add.json()["total"] == 1

    r_add_dup = client.post(
        f"/api/v1/courses/{course.id}/roster/",
        data=json.dumps({"student_id": "201112224", "full_name": "Duplicate ID"}),
        content_type="application/json",
    )
    assert r_add_dup.status_code == 409

    r_add2 = client.post(
        f"/api/v1/courses/{course.id}/roster/",
        data=json.dumps({"student_id": "203334446", "full_name": "Avi Mizrahi"}),
        content_type="application/json",
    )
    assert r_add2.status_code == 201

    # Create a closed past session + attendance + homework for 201112224 before editing her ID
    past_sess = LectureSession.objects.create(
        course=course, title="Past Lesson", status=LectureSession.Status.CLOSED
    )
    AttendanceRecord.objects.create(
        session=past_sess,
        student_id="201112224",
        student_name="נועה כהן",
        roster_entry_id=entry_id,
        status=AttendanceRecord.Status.PRESENT,
        approval_status=AttendanceRecord.ApprovalStatus.APPROVED,
    )
    hw = HomeworkAssignment.objects.create(course=course, title="Past HW", prompt="Do task")
    HomeworkSubmission.objects.create(
        assignment=hw,
        student_id="201112224",
        student_name="נועה כהן",
        submission_type=HomeworkSubmission.SubmissionType.FILE_OR_TEXT,
        code_content="print(1)",
    )

    r_patch = client.patch(
        f"/api/v1/courses/{course.id}/roster/{entry_id}/",
        data=json.dumps({"student_id": "201119997", "full_name": "נועה כהן-לוי", "email": "noal@uni.edu"}),
        content_type="application/json",
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["entry"]["student_id"] == "201119997"
    assert r_patch.json()["entry"]["full_name"] == "נועה כהן-לוי"

    # Old ID loses access to course & past lesson; new ID retains access & migrated history
    old_stu = student_client("201112224")
    old_sess_res = old_stu.get(
        f"/api/v1/sessions/{past_sess.session_code}/live-state/?portal=student"
    ).json()
    assert old_sess_res["student_access"]["allowed"] is False
    assert old_sess_res["student_access"]["status"] == "NOT_ENROLLED"
    old_course_res = old_stu.post(f"/student/courses/{course.id}/", {"student_id": "201112224"})
    assert "Verify Course Access" in old_course_res.content.decode("utf-8")

    new_stu = student_client("201119997")
    new_sess_res = new_stu.get(
        f"/api/v1/sessions/{past_sess.session_code}/live-state/?portal=student"
    ).json()
    assert new_sess_res["student_access"]["allowed"] is True
    assert AttendanceRecord.objects.filter(session=past_sess, student_id="201119997").exists()
    assert not AttendanceRecord.objects.filter(session=past_sess, student_id="201112224").exists()
    assert HomeworkSubmission.objects.filter(assignment=hw, student_id="201119997").exists()
    assert not HomeworkSubmission.objects.filter(assignment=hw, student_id="201112224").exists()

    # Cross-teacher isolation -> 403
    other_client = Client()
    other_client.force_login(other)
    assert other_client.get(f"/api/v1/courses/{course.id}/roster/").status_code == 403
    assert other_client.delete(f"/api/v1/courses/{course.id}/roster/{entry_id}/").status_code == 403

    r_search = client.get(f"/api/v1/courses/{course.id}/roster/?q=Mizrahi")
    assert [e["student_id"] for e in r_search.json()["entries"]] == ["203334446"]

    r_del = client.delete(f"/api/v1/courses/{course.id}/roster/{entry_id}/")
    assert r_del.status_code == 200
    assert r_del.json()["total"] == 1
    assert not AttendanceRecord.objects.filter(session__course=course, student_id="201119997").exists()
    assert not HomeworkSubmission.objects.filter(assignment__course=course, student_id="201119997").exists()
    del_sess_res = new_stu.get(
        f"/api/v1/sessions/{past_sess.session_code}/live-state/?portal=student"
    ).json()
    assert del_sess_res["student_access"]["allowed"] is False
    assert del_sess_res["student_access"]["status"] == "NOT_ENROLLED"
    del_course_res = new_stu.post(f"/student/courses/{course.id}/", {"student_id": "201119997"})
    assert "Verify Course Access" in del_course_res.content.decode("utf-8")

    r_clr = client.post(f"/api/v1/courses/{course.id}/roster/clear/")
    assert r_clr.status_code == 200
    assert r_clr.json()["deleted_count"] == 1
    assert course.roster_count() == 0

    # 4. Delete course
    res_dc = client.post(f"/lecturer/courses/{course.id}/delete/")
    assert res_dc.status_code == 302
    assert not Course.objects.filter(pk=course.id).exists()


def _build_mock_pptx_bytes(slides_spec: list[tuple[str, str, str]]) -> bytes:
    from pptx import Presentation

    prs = Presentation()
    layout = prs.slide_layouts[1]
    for title, body, notes in slides_spec:
        slide = prs.slides.add_slide(layout)
        slide.shapes.title.text = title
        slide.placeholders[1].text = body
        if notes:
            slide.notes_slide.notes_text_frame.text = notes
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


@pytest.mark.django_db
def test_create_homework_with_pdf_and_pptx_documents(settings):
    prof = _create_lecturer("prof_doc")
    other = _create_lecturer("other_doc")
    course, session = _create_course_and_session(prof, "DOC101")

    client = Client()
    client.force_login(prof)

    # 1. Missing both prompt and document -> rejected
    r_empty = client.post(
        f"/lecturer/courses/{course.id}/homework/create/",
        {"title": "Empty HW", "prompt": ""},
    )
    assert r_empty.status_code == 302
    assert HomeworkAssignment.objects.filter(course=course).count() == 0

    # 2. Unsupported extension -> rejected
    bad_file = SimpleUploadedFile("malware.exe", b"MZ...", content_type="application/octet-stream")
    r_bad = client.post(
        f"/lecturer/courses/{course.id}/homework/create/",
        {"title": "Bad File HW", "prompt": "", "assignment_file": bad_file},
    )
    assert r_bad.status_code == 302
    assert HomeworkAssignment.objects.filter(course=course).count() == 0

    # 3. Create assignment with ONLY a PowerPoint deck (.pptx) — no written prompt
    pptx_bytes = _build_mock_pptx_bytes(
        [
            ("Exercise 3: Design Patterns", "Implement Strategy and Observer patterns.", "Check UML clarity"),
            ("Grading Breakdown", "60% architecture, 40% unit tests", ""),
        ]
    )
    pptx_upload = SimpleUploadedFile(
        "ex3_slides.pptx",
        pptx_bytes,
        content_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
    )
    r_create = client.post(
        f"/lecturer/courses/{course.id}/homework/create/",
        {"title": "Ex3 Design Patterns", "prompt": "", "assignment_file": pptx_upload},
    )
    assert r_create.status_code == 302
    hw = HomeworkAssignment.objects.get(course=course, title="Ex3 Design Patterns")
    assert hw.has_attachment
    assert hw.attachment_name == "ex3_slides.pptx"
    assert "[Slide 1]" in hw.attachment_extracted_text
    assert "Strategy and Observer" in hw.attachment_extracted_text
    assert "[Speaker Notes]" in hw.attachment_extracted_text
    assert "60% architecture" in hw.attachment_extracted_text

    # Unidentified visitor sees Check-In portal without leaked homework, and 403 on attachment
    stu_client = Client()
    r_portal = stu_client.get(f"/s/{session.session_code}/")
    assert r_portal.status_code == 200
    assert "ex3_slides.pptx" not in r_portal.content.decode("utf-8")
    assert stu_client.get(f"/homework/{hw.id}/attachment/").status_code == 403

    # Enrolled roster student unlocks homework in live-state and signed-cookie portal downloads
    r_id = stu_client.post(
        f"/api/v1/sessions/{session.session_code}/identify/",
        data=json.dumps({"student_id": "318920105"}),
        content_type="application/json",
    )
    assert r_id.status_code == 200
    assert r_id.json()["allowed"] is True
    live_data = stu_client.get(f"/api/v1/sessions/{session.session_code}/live-state/").json()
    assert any(item["attachment_name"] == "ex3_slides.pptx" for item in live_data["assignments"])

    r_hw_page = stu_client.get(f"/homework/{hw.id}/student/")
    assert r_hw_page.status_code == 200
    assert "ex3_slides.pptx" in r_hw_page.content.decode("utf-8")

    r_dl = stu_client.get(f"/homework/{hw.id}/attachment/")
    assert r_dl.status_code == 200
    assert r_dl["X-Content-Type-Options"] == "nosniff"
    assert r_dl["Content-Disposition"].startswith("attachment;")
    assert r_dl.content == pptx_bytes

    # Cross-teacher cannot overwrite attachment
    other_client = Client()
    other_client.force_login(other)
    r_forbidden = other_client.post(
        f"/lecturer/homework/{hw.id}/attachment/",
        {"action": "remove"},
    )
    assert r_forbidden.status_code == 404

    # Cannot remove sole document when prompt is empty
    r_cant_remove = client.post(
        f"/lecturer/homework/{hw.id}/attachment/",
        {"action": "remove"},
    )
    assert r_cant_remove.status_code == 302
    hw.refresh_from_db()
    assert hw.has_attachment

    # 4. Replace with PDF document -> inline viewable + passed to Gemini as PDF Part
    minimal_pdf = (
        b"%PDF-1.4\n1 0 obj<<>>endobj\n"
        b"trailer<<>>\n%%EOF\n"
    )
    pdf_upload = SimpleUploadedFile("assignment_3.pdf", minimal_pdf, content_type="application/pdf")
    r_replace = client.post(
        f"/lecturer/homework/{hw.id}/attachment/",
        {"assignment_file": pdf_upload},
    )
    assert r_replace.status_code == 302
    hw.refresh_from_db()
    assert hw.is_pdf_attachment
    assert hw.attachment_name == "assignment_3.pdf"

    r_inline = stu_client.get(f"/homework/{hw.id}/attachment/")
    assert r_inline.status_code == 200
    assert r_inline["Content-Type"] == "application/pdf"
    assert r_inline["Content-Disposition"].startswith("inline;")

    r_force_dl = stu_client.get(f"/homework/{hw.id}/attachment/?download=1")
    assert r_force_dl["Content-Disposition"].startswith("attachment;")

    # Verify batch AI grading sends PDF Part when evaluating cohort
    HomeworkSubmission.objects.create(
        assignment=hw,
        student_id="318920105",
        student_name="Dana Levi",
        submission_type=HomeworkSubmission.SubmissionType.FILE_OR_TEXT,
        code_content="class Strategy: pass",
    )
    settings.GEMINI_API_KEY = "test-key"
    mock_client = MagicMock()
    mock_client.models.generate_content.return_value = SimpleNamespace(
        text=json.dumps(
            {
                "cohort_summary": "Good adherence to attached PDF spec.",
                "reviews": [
                    {
                        "student_label": "S1",
                        "score": 88,
                        "qualitative_feedback": "Matches PDF requirements cleanly.",
                        "anonymized_peer_insight": "Above median compared to peers.",
                    }
                ],
            }
        )
    )
    with patch("classroom.services.gemini_ai.GeminiAIService._get_client", return_value=mock_client):
        res_analyze = client.post(f"/api/v1/homework/{hw.id}/analyze/")
    assert res_analyze.status_code == 200
    call_contents = mock_client.models.generate_content.call_args.kwargs["contents"]
    assert isinstance(call_contents, list) and len(call_contents) == 2


@pytest.mark.django_db
def test_delete_lecture_session():
    prof = _create_lecturer("prof_del_sess")
    other = _create_lecturer("other_del_sess")
    course, session = _create_course_and_session(prof, "DELS101")
    AttendanceRecord.objects.create(
        session=session,
        student_id="318920105",
        student_name="Dana Levi",
        status=AttendanceRecord.Status.PRESENT,
    )

    owner_client = Client()
    owner_client.force_login(prof)
    detail_html = owner_client.get(f"/lecturer/courses/{course.id}/").content.decode("utf-8")
    assert f"/lecturer/sessions/{session.session_code}/delete/" in detail_html

    other_client = Client()
    other_client.force_login(other)
    r_other = other_client.post(f"/lecturer/sessions/{session.session_code}/delete/")
    assert r_other.status_code == 404
    assert LectureSession.objects.filter(pk=session.id).exists()

    r_del = owner_client.post(f"/lecturer/sessions/{session.session_code}/delete/")
    assert r_del.status_code == 302
    assert r_del.url == f"/lecturer/courses/{course.id}/"
    assert not LectureSession.objects.filter(pk=session.id).exists()
    assert Course.objects.filter(pk=course.id).exists()


@pytest.mark.django_db
def test_create_session_starts_closed_until_started_from_dashboard():
    prof = _create_lecturer("prof_manual_start")
    course = Course.objects.create(lecturer=prof, code="MS101", title="Manual Start")
    CourseRosterEntry.objects.create(
        course=course, student_id="318920105", full_name="Dana Levi"
    )

    owner_client = Client()
    owner_client.force_login(prof)
    course_html = owner_client.get(f"/lecturer/courses/{course.id}/").content.decode("utf-8")
    assert 'name="late_cutoff_minutes"' not in course_html

    r_create = owner_client.post(
        f"/lecturer/courses/{course.id}/sessions/create/",
        {"title": "Lesson 02"},
    )
    assert r_create.status_code == 302
    session = LectureSession.objects.get(course=course, title="Lesson 02")
    assert session.status == LectureSession.Status.CLOSED
    assert session.is_active() is False
    assert session.closed_at is None
    initial_started_at = session.started_at

    # Dashboard renders OFFLINE + "Start Session" button + Late Cutoff control before teacher starts it
    dash_html = owner_client.get(f"/lecturer/sessions/{session.session_code}/").content.decode("utf-8")
    assert "Start Session" in dash_html
    assert "OFFLINE" in dash_html
    assert 'id="late-cutoff-input"' in dash_html

    # Updating Late Cutoff from lesson dashboard works for owner and returns 404 for another teacher
    other = _create_lecturer("other_manual_start")
    other_client = Client()
    other_client.force_login(other)
    assert other_client.post(
        f"/lecturer/sessions/{session.session_code}/late-cutoff/",
        {"late_cutoff_minutes": "30"},
    ).status_code == 404

    r_cutoff = owner_client.post(
        f"/lecturer/sessions/{session.session_code}/late-cutoff/",
        {"late_cutoff_minutes": "25"},
    )
    assert r_cutoff.status_code == 302
    session.refresh_from_db()
    assert session.late_cutoff_minutes == 25

    # Student check-in blocked with 409 SESSION_CLOSED until teacher starts the lesson
    stu_client = Client()
    _, pin = AttendanceTokenService.generate_token_and_pin(session)
    r_blocked = stu_client.post(
        f"/api/v1/sessions/{session.session_code}/checkin/",
        data=json.dumps(
            {"student_id": "318920105", "student_name": "Dana Levi", "token": pin}
        ),
        content_type="application/json",
    )
    assert r_blocked.status_code == 409
    assert r_blocked.json()["error_code"] == "SESSION_CLOSED"

    # Teacher clicks Start Session from lesson dashboard
    r_start = owner_client.post(f"/lecturer/sessions/{session.session_code}/toggle-status/")
    assert r_start.status_code == 302
    session.refresh_from_db()
    assert session.status == LectureSession.Status.ACTIVE
    assert session.is_active() is True
    assert session.started_at >= initial_started_at

    # Now student check-in succeeds
    _, pin_after = AttendanceTokenService.generate_token_and_pin(session)
    r_ok = stu_client.post(
        f"/api/v1/sessions/{session.session_code}/checkin/",
        data=json.dumps(
            {"student_id": "318920105", "student_name": "Dana Levi", "token": pin_after}
        ),
        content_type="application/json",
    )
    assert r_ok.status_code == 201


@pytest.mark.django_db
def test_pre_class_prepared_polls_and_one_click_launch():
    prof = _create_lecturer("prof_prep_poll")
    other = _create_lecturer("other_prep_poll")
    _, session = _create_course_and_session(prof, "PPOL1")

    client = Client()
    client.force_login(prof)

    # Save two polls pre-class without launching them
    r1 = client.post(
        f"/api/v1/sessions/{session.session_code}/polls/",
        data=json.dumps(
            {
                "preset_type": "CUSTOM",
                "question": "Midterm Date Preference?",
                "options": ["Monday", "Wednesday"],
                "launch_now": False,
            }
        ),
        content_type="application/json",
    )
    assert r1.status_code == 201
    p1_id = r1.json()["id"]
    assert r1.json()["is_active"] is False
    assert r1.json()["closed_at"] is None

    r2 = client.post(
        f"/api/v1/sessions/{session.session_code}/polls/",
        data=json.dumps(
            {
                "preset_type": "CUSTOM",
                "question": "Need a 5-min break?",
                "options": ["Yes", "Keep going"],
                "launch_now": False,
            }
        ),
        content_type="application/json",
    )
    assert r2.status_code == 201
    p2_id = r2.json()["id"]

    # Student live state sees NO active_poll and NO poll_history for unlaunched drafts
    stu_state = student_client("318920105").get(
        f"/api/v1/sessions/{session.session_code}/live-state/"
    ).json()
    assert stu_state["active_poll"] is None
    assert stu_state["poll_history"] == []
    assert "prepared_polls" not in stu_state

    # Lecturer live state sees both in prepared_polls
    lec_state = client.get(f"/api/v1/sessions/{session.session_code}/live-state/").json()
    assert [p["id"] for p in lec_state["prepared_polls"]] == [p1_id, p2_id]

    # Another teacher cannot launch or delete
    other_client = Client()
    other_client.force_login(other)
    assert other_client.post(f"/api/v1/polls/{p1_id}/launch/").status_code == 403
    assert other_client.post(f"/api/v1/polls/{p1_id}/delete/").status_code == 403

    # 1-click launch first prepared poll mid-lesson
    r_launch1 = client.post(f"/api/v1/polls/{p1_id}/launch/")
    assert r_launch1.status_code == 200
    assert r_launch1.json()["is_active"] is True

    stu_after1 = student_client("318920105").get(
        f"/api/v1/sessions/{session.session_code}/live-state/"
    ).json()
    assert stu_after1["active_poll"]["id"] == p1_id
    lec_after1 = client.get(f"/api/v1/sessions/{session.session_code}/live-state/").json()
    assert [p["id"] for p in lec_after1["prepared_polls"]] == [p2_id]

    # 1-click launch second prepared poll -> closes first poll into history
    r_launch2 = client.post(f"/api/v1/polls/{p2_id}/launch/")
    assert r_launch2.status_code == 200
    stu_after2 = student_client("318920105").get(
        f"/api/v1/sessions/{session.session_code}/live-state/"
    ).json()
    assert stu_after2["active_poll"]["id"] == p2_id
    assert [hp["id"] for hp in stu_after2["poll_history"]] == [p1_id]

    # Prepare one more and delete it
    r3 = client.post(
        f"/api/v1/sessions/{session.session_code}/polls/",
        data=json.dumps(
            {
                "preset_type": "CUSTOM",
                "question": "Discard me",
                "options": ["X"],
                "launch_now": False,
            }
        ),
        content_type="application/json",
    )
    p3_id = r3.json()["id"]
    r_del3 = client.post(f"/api/v1/polls/{p3_id}/delete/")
    assert r_del3.status_code == 200
    assert not Poll.objects.filter(pk=p3_id).exists()


@pytest.mark.django_db
def test_student_access_gate_roster_and_pending_approval():
    prof = _create_lecturer("prof_gate")
    course, session = _create_course_and_session(prof, "GATE101")
    hw = HomeworkAssignment.objects.create(
        course=course,
        title="Secret Architecture Exercise",
        prompt="Secret rubric prompt details",
        attachment_name="brief.txt",
        attachment_content_type="text/plain",
        attachment_data=b"Secret homework attachment bytes",
    )
    comment = ClassroomInteractionService.post_comment(
        session, "318920105", "Dana Levi", "QUESTION", "What is DIP?"
    )
    poll = ClassroomInteractionService.launch_poll(
        session, preset_type="YESNO", question="Follow along?"
    )
    opt_id = poll.options.first().id
    session.video_summary_published = {
        "executive_summary": "Confidential lecture notes",
        "key_concepts": ["DIP"],
        "topic_timeline": ["00:00 Intro"],
        "action_items": ["Do HW"],
    }
    session.summary_status = LectureSession.SummaryStatus.PUBLISHED
    session.save(update_fields=["video_summary_published", "summary_status"])

    # 1. Unidentified visitor gets locked live-state & gated HTML/APIs
    anon = Client()
    s_html = anon.get(f"/s/{session.session_code}/").content.decode("utf-8")
    assert "Secret Architecture Exercise" not in s_html

    locked = anon.get(f"/api/v1/sessions/{session.session_code}/live-state/").json()
    assert locked["student_access"]["allowed"] is False
    assert locked["student_access"]["status"] == "UNIDENTIFIED"
    assert locked["active_poll"] is None
    assert locked["poll_history"] == []
    assert locked["comments"] == []
    assert locked["published_summary"] is None
    assert locked["assignments"] == []
    assert "qr_token" not in locked
    assert "checked_in_count" not in locked

    assert anon.post(
        f"/api/v1/sessions/{session.session_code}/comments/",
        data=json.dumps({"category": "QUESTION", "body": "Sneak in?"}),
        content_type="application/json",
    ).status_code == 403
    assert anon.post(
        f"/api/v1/comments/{comment.id}/replies/",
        data=json.dumps({"body": "Sneak reply"}),
        content_type="application/json",
    ).status_code == 403
    assert anon.post(f"/api/v1/comments/{comment.id}/upvote/").status_code == 403
    assert anon.post(
        f"/api/v1/polls/{poll.id}/vote/",
        data=json.dumps({"option_id": opt_id}),
        content_type="application/json",
    ).status_code == 403

    hw_gate = anon.get(f"/homework/{hw.id}/student/")
    assert hw_gate.status_code == 200
    hw_gate_html = hw_gate.content.decode("utf-8")
    assert "Verify Course Access" in hw_gate_html
    assert "Secret rubric prompt details" not in hw_gate_html
    assert "Secret Architecture Exercise" not in hw_gate_html
    assert anon.get(f"/homework/{hw.id}/attachment/").status_code == 403
    assert anon.post(
        f"/api/v1/homework/{hw.id}/submit/",
        data=json.dumps({"student_id": "999000110", "student_name": "Guest", "code_content": "pass"}),
        content_type="application/json",
    ).status_code == 403
    assert anon.get(f"/api/v1/homework/{hw.id}/my-review/?student_id=999000110").status_code == 403

    # 2. Off-roster student checks in -> PENDING -> still locked out until lecturer approves
    guest = Client()
    id_res = guest.post(
        f"/api/v1/sessions/{session.session_code}/identify/",
        data=json.dumps({"student_id": "999000110"}),
        content_type="application/json",
    )
    assert id_res.status_code == 200
    assert id_res.json()["allowed"] is False
    assert id_res.json()["status"] == "NOT_ENROLLED"

    token, _ = AttendanceTokenService.generate_token_and_pin(session)
    chk = guest.post(
        f"/api/v1/sessions/{session.session_code}/checkin/",
        data=json.dumps({"student_id": "999000110", "student_name": "Guest Student", "token": token}),
        content_type="application/json",
    )
    assert chk.status_code == 201
    chk_json = chk.json()
    assert chk_json["approval_status"] == "PENDING"
    assert chk_json["access_allowed"] is False
    rec_id = chk_json["id"]

    pending_state = guest.get(f"/api/v1/sessions/{session.session_code}/live-state/").json()
    assert pending_state["student_access"]["allowed"] is False
    assert pending_state["student_access"]["status"] == "PENDING"
    assert pending_state["comments"] == []
    assert pending_state["active_poll"] is None
    assert pending_state["published_summary"] is None
    assert pending_state["assignments"] == []
    assert guest.post(
        f"/api/v1/sessions/{session.session_code}/comments/",
        data=json.dumps({"student_id": "999000110", "student_name": "Guest Student", "body": "Still pending"}),
        content_type="application/json",
    ).status_code == 403
    assert guest.get(f"/homework/{hw.id}/attachment/").status_code == 403

    # Rejecting an off-roster pending student deletes their attendance record completely
    guest2 = Client()
    chk2 = guest2.post(
        f"/api/v1/sessions/{session.session_code}/checkin/",
        data=json.dumps({"student_id": "999000227", "student_name": "Unwanted Guest", "token": token}),
        content_type="application/json",
    )
    assert chk2.status_code == 201
    rec2_id = chk2.json()["id"]

    # 3. Lecturer approves off-roster check-in -> guest immediately unlocks session + course homework
    prof_client = Client()
    prof_client.force_login(prof)
    mod_del = prof_client.patch(
        f"/api/v1/attendance/{rec2_id}/moderate/",
        data=json.dumps({"action": "reject"}),
        content_type="application/json",
    )
    assert mod_del.status_code == 200
    assert mod_del.json()["deleted"] is True
    assert not AttendanceRecord.objects.filter(pk=rec2_id).exists()
    lec_after_rej = prof_client.get(f"/api/v1/sessions/{session.session_code}/live-state/").json()
    assert not any(r["student_id"] == "999000227" for r in lec_after_rej["attendance_rows"])
    guest2_state = guest2.get(
        f"/api/v1/sessions/{session.session_code}/live-state/?portal=student"
    ).json()
    assert guest2_state["student_access"]["allowed"] is False
    assert guest2_state["student_access"]["status"] == "NOT_ENROLLED"

    mod_ok = prof_client.patch(
        f"/api/v1/attendance/{rec_id}/moderate/",
        data=json.dumps({"action": "approve", "add_to_roster": False}),
        content_type="application/json",
    )
    assert mod_ok.status_code == 200

    approved_state = guest.get(f"/api/v1/sessions/{session.session_code}/live-state/").json()
    assert approved_state["student_access"]["allowed"] is True
    assert approved_state["student_access"]["status"] == "APPROVED"
    assert len(approved_state["comments"]) == 1
    assert approved_state["active_poll"]["id"] == poll.id
    assert approved_state["published_summary"]["executive_summary"] == "Confidential lecture notes"
    assert len(approved_state["assignments"]) == 1

    assert guest.post(
        f"/api/v1/sessions/{session.session_code}/comments/",
        data=json.dumps({"student_id": "999000110", "student_name": "Guest Student", "body": "Approved Q!"}),
        content_type="application/json",
    ).status_code == 201
    assert guest.post(
        f"/api/v1/comments/{comment.id}/replies/",
        data=json.dumps({"author_id": "999000110", "author_name": "Guest Student", "body": "Agree"}),
        content_type="application/json",
    ).status_code == 201
    up1 = guest.post(
        f"/api/v1/comments/{comment.id}/upvote/",
        data=json.dumps({"student_id": "999000110"}),
        content_type="application/json",
    )
    assert up1.status_code == 200
    assert up1.json()["has_upvoted"] is True
    assert guest.post(
        f"/api/v1/comments/{comment.id}/upvote/",
        data=json.dumps({"student_id": "999000110"}),
        content_type="application/json",
    ).status_code == 409
    assert guest.post(
        f"/api/v1/polls/{poll.id}/vote/",
        data=json.dumps({"student_id": "999000110", "option_id": opt_id}),
        content_type="application/json",
    ).status_code == 201

    hw_ok = guest.get(f"/homework/{hw.id}/student/")
    assert "Secret rubric prompt details" in hw_ok.content.decode("utf-8")
    assert guest.get(f"/homework/{hw.id}/attachment/").status_code == 200
    assert guest.post(
        f"/api/v1/homework/{hw.id}/submit/",
        data=json.dumps({"student_id": "999000110", "student_name": "Guest Student", "code_content": "x = 1"}),
        content_type="application/json",
    ).status_code == 201

    # 4. Closed second session in the same course: roster student unlocks offline,
    # while session-only approved guest still needs approval for the new session.
    session2 = LectureSession.objects.create(
        course=course,
        session_code="GATE02",
        title="Lecture 02 (Closed)",
        status=LectureSession.Status.CLOSED,
    )
    ClassroomInteractionService.post_comment(
        session2, "318920105", "Dana Levi", "QUESTION", "Offline question?"
    )
    s2_guest = guest.get(f"/api/v1/sessions/{session2.session_code}/live-state/").json()
    assert s2_guest["student_access"]["allowed"] is False

    roster_stu = Client()
    r_ident = roster_stu.post(
        f"/api/v1/sessions/{session2.session_code}/identify/",
        data=json.dumps({"student_id": "318920105"}),
        content_type="application/json",
    )
    assert r_ident.status_code == 200
    assert r_ident.json()["allowed"] is True
    assert r_ident.json()["status"] == "ROSTER"
    s2_roster = roster_stu.get(f"/api/v1/sessions/{session2.session_code}/live-state/").json()
    assert s2_roster["student_access"]["allowed"] is True
    assert len(s2_roster["comments"]) == 1

    # 5. Rejecting an attendance record revokes session access even for a roster student
    dana_rec = AttendanceRegistrationService.register_check_in(
        session=session,
        student_id="318920105",
        student_name="Dana Levi",
        candidate_token=token,
    )
    prof_client.patch(
        f"/api/v1/attendance/{dana_rec.id}/moderate/",
        data=json.dumps({"action": "reject"}),
        content_type="application/json",
    )
    rejected_state = student_client("318920105").get(
        f"/api/v1/sessions/{session.session_code}/live-state/"
    ).json()
    assert rejected_state["student_access"]["allowed"] is False
    assert rejected_state["student_access"]["status"] == "REJECTED"
    assert rejected_state["comments"] == []
    assert student_client("318920105").post(
        f"/api/v1/sessions/{session.session_code}/comments/",
        data=json.dumps({"student_id": "318920105", "student_name": "Dana Levi", "body": "Blocked"}),
        content_type="application/json",
    ).status_code == 403

    # 6. Direct homework POST verification sets signed cookie only for roster/approved IDs
    direct = Client()
    invalid_verify = direct.post(f"/homework/{hw.id}/student/", {"student_id": "000000999"})
    assert invalid_verify.status_code == 200
    assert "Invalid Israeli ID checksum" in invalid_verify.content.decode("utf-8")
    assert "Secret rubric prompt details" not in invalid_verify.content.decode("utf-8")

    bad_verify = direct.post(f"/homework/{hw.id}/student/", {"student_id": "999000334"})
    assert bad_verify.status_code == 200
    assert "Secret rubric prompt details" not in bad_verify.content.decode("utf-8")
    assert direct.get(f"/homework/{hw.id}/attachment/").status_code == 403

    good_verify = direct.post(f"/homework/{hw.id}/student/", {"student_id": "318920105"})
    assert good_verify.status_code == 302
    assert "Secret rubric prompt details" in direct.get(f"/homework/{hw.id}/student/").content.decode("utf-8")
    assert direct.get(f"/homework/{hw.id}/attachment/").status_code == 200

    # 7. Same-browser logged-in lecturer opening student portal still hits student access gate
    #    (no student cookie), whatever student_id the request carries.
    prof_stu_poll = prof_client.get(
        f"/api/v1/sessions/{session.session_code}/live-state/?portal=student&student_id=318920105"
    ).json()
    assert prof_stu_poll["student_access"]["allowed"] is False
    assert prof_stu_poll["student_access"]["status"] == "UNIDENTIFIED"
    assert prof_stu_poll["comments"] == []
    assert prof_stu_poll["active_poll"] is None
    assert prof_stu_poll["assignments"] == []

    # Lecturer posting a comment as student without an approved ID is still blocked (403)
    assert prof_client.post(
        f"/api/v1/sessions/{session.session_code}/comments/",
        data=json.dumps({"student_id": "", "student_name": "Prof", "body": "Test"}),
        content_type="application/json",
    ).status_code == 403

    # Direct homework URL shows verification gate unless ?preview=lecturer is used
    prof_direct_hw = prof_client.get(f"/homework/{hw.id}/student/").content.decode("utf-8")
    assert "Verify Course Access" in prof_direct_hw
    prof_preview_hw = prof_client.get(f"/homework/{hw.id}/student/?preview=lecturer").content.decode("utf-8")
    assert "Secret rubric prompt details" in prof_preview_hw

    # Signed cookie holds 318920105 on `direct`; a request ID (empty here) does not override it
    ignored = direct.get(
        f"/api/v1/sessions/{session2.session_code}/live-state/?portal=student&student_id="
    ).json()["student_access"]
    assert ignored["allowed"] is True
    assert ignored["student_id"] == "318920105"
    clear_res = direct.post(
        f"/api/v1/sessions/{session2.session_code}/identify/",
        data=json.dumps({"student_id": ""}),
        content_type="application/json",
    )
    assert clear_res.status_code == 200
    assert clear_res.json()["allowed"] is False
    assert direct.get(f"/homework/{hw.id}/attachment/").status_code == 403

    # 8. Saved student ID + name cookies drive compact card + Change-to-clear workflow
    id_save = direct.post(
        f"/api/v1/sessions/{session2.session_code}/identify/",
        data=json.dumps({"student_id": "318920105", "student_name": "Dana Levi"}),
        content_type="application/json",
    )
    assert id_save.status_code == 200
    assert id_save.json()["allowed"] is True
    assert "smartclass_student_id" in direct.cookies
    assert "smartclass_student_name" in direct.cookies

    portal_saved = direct.get(f"/s/{session2.session_code}/").content.decode("utf-8")
    assert 'COOKIE_SID = "318920105"' in portal_saved
    assert 'COOKIE_NAME = "Dana Levi"' in portal_saved
    assert 'id="identity-saved-view"' in portal_saved
    assert 'id="change-id-btn"' in portal_saved

    # Pressing Change deletes both cookies before user enters new ID/name
    id_clear = direct.post(
        f"/api/v1/sessions/{session2.session_code}/identify/",
        data=json.dumps({"student_id": "", "student_name": ""}),
        content_type="application/json",
    )
    assert id_clear.status_code == 200
    assert direct.cookies["smartclass_student_id"].value == ""
    assert direct.cookies["smartclass_student_name"].value == ""
    portal_cleared = direct.get(f"/s/{session2.session_code}/").content.decode("utf-8")
    assert 'COOKIE_SID = ""' in portal_cleared
    assert 'COOKIE_NAME = ""' in portal_cleared


@pytest.mark.django_db
def test_israeli_id_and_full_name_validation_everywhere():
    prof = _create_lecturer("prof_val")
    course, session = _create_course_and_session(prof, "VAL1")
    hw = HomeworkAssignment.objects.create(course=course, title="HW Val", prompt="Check")
    token, _ = AttendanceTokenService.generate_token_and_pin(session)
    poll = ClassroomInteractionService.launch_poll(session, preset_type="YESNO", question="Ok?")
    opt_id = poll.options.first().id
    comment = ClassroomInteractionService.post_comment(
        session, "318920105", "Dana Levi", "QUESTION", "Initial question"
    )

    # 1. Core validator rules: padding, check digit, all-zeros, and first+last name rules
    assert StudentIdentityValidator.validate_israeli_id("31892011") == "031892011"
    assert StudentIdentityValidator.validate_israeli_id("031892011") == "031892011"
    assert StudentIdentityValidator.validate_full_name("Noa Ben-Ami") == "Noa Ben-Ami"
    assert StudentIdentityValidator.validate_full_name("  ג'ון   כהן-לוי  ") == "ג'ון כהן-לוי"

    bad_ids = ["000000000", "222222222", "123456789", "2", "318-920105", "abc"]
    bad_names = ["Dana", "Dana 2", "A Levi", "Dana L.", "Dana @Levi", "123 456"]

    prof_client = Client()
    prof_client.force_login(prof)
    stu_client = Client()

    # 2. Roster manual add & edit reject bad IDs and bad names (422)
    for bad_id in bad_ids:
        res = prof_client.post(
            f"/api/v1/courses/{course.id}/roster/",
            data=json.dumps({"student_id": bad_id, "full_name": "Valid Name"}),
            content_type="application/json",
        )
        assert res.status_code == 422

    for bad_name in bad_names:
        res = prof_client.post(
            f"/api/v1/courses/{course.id}/roster/",
            data=json.dumps({"student_id": "031892011", "full_name": bad_name}),
            content_type="application/json",
        )
        assert res.status_code == 422

    # 3. CSV import rejects bad rows atomically (400), then accepts 8-digit leading-zero ID -> 9 digits
    bad_csv = SimpleUploadedFile(
        "bad_tz.csv",
        b"Student ID,Full Name\n123456789,Valid Name\n031892011,SingleWord\n",
        content_type="text/csv",
    )
    assert prof_client.post(f"/api/v1/courses/{course.id}/roster/import/", {"file": bad_csv}).status_code == 400
    assert not CourseRosterEntry.objects.filter(course=course, student_id="031892011").exists()

    ok_csv = SimpleUploadedFile(
        "good_tz.csv",
        "Student ID,Full Name\n31892011,נועה בן-עמי\n".encode("utf-8"),
        content_type="text/csv",
    )
    res_imp = prof_client.post(f"/api/v1/courses/{course.id}/roster/import/", {"file": ok_csv})
    assert res_imp.status_code == 200
    assert CourseRosterEntry.objects.filter(course=course, student_id="031892011").exists()

    # Update roster entry also validates
    entry = CourseRosterEntry.objects.get(course=course, student_id="031892011")
    assert prof_client.patch(
        f"/api/v1/courses/{course.id}/roster/{entry.id}/",
        data=json.dumps({"student_id": "222222222", "full_name": "נועה בן-עמי"}),
        content_type="application/json",
    ).status_code == 422

    # 4. Identify, Check-in, and Manual Attendance reject invalid IDs & single-word names (422)
    assert stu_client.post(
        f"/api/v1/sessions/{session.session_code}/identify/",
        data=json.dumps({"student_id": "222222222", "student_name": "Valid Name"}),
        content_type="application/json",
    ).status_code == 422
    assert stu_client.post(
        f"/api/v1/sessions/{session.session_code}/identify/",
        data=json.dumps({"student_id": "031892011", "student_name": "SingleWord"}),
        content_type="application/json",
    ).status_code == 422

    # Check-in using 8-digit leading-zero ID matches zero-padded 9-digit roster entry -> APPROVED
    chk_bad_name = stu_client.post(
        f"/api/v1/sessions/{session.session_code}/checkin/",
        data=json.dumps({"student_id": "31892011", "student_name": "Noa1", "token": token}),
        content_type="application/json",
    )
    assert chk_bad_name.status_code == 422

    chk_ok = stu_client.post(
        f"/api/v1/sessions/{session.session_code}/checkin/",
        data=json.dumps({"student_id": "31892011", "student_name": "נועה בן-עמי", "token": token}),
        content_type="application/json",
    )
    assert chk_ok.status_code == 201
    assert chk_ok.json()["student_id"] == "031892011"
    assert chk_ok.json()["not_on_roster"] is False
    assert chk_ok.json()["approval_status"] == "APPROVED"

    # Hebrew name cookie round-trips cleanly across HTTP requests without latin-1 errors
    from django.utils.html import escapejs

    hebrew_portal = stu_client.get(f"/s/{session.session_code}/").content.decode("utf-8")
    assert 'COOKIE_SID = "031892011"' in hebrew_portal
    assert f'COOKIE_NAME = "{escapejs("נועה בן-עמי")}"' in hebrew_portal

    assert prof_client.post(
        f"/api/v1/sessions/{session.session_code}/attendance/manual/",
        data=json.dumps({"student_id": "2", "student_name": "Bad", "status": "PRESENT"}),
        content_type="application/json",
    ).status_code == 422
    assert prof_client.post(
        f"/api/v1/sessions/{session.session_code}/attendance/manual/",
        data=json.dumps({"student_id": "999000334", "student_name": "", "status": "PRESENT"}),
        content_type="application/json",
    ).status_code == 422

    # 5. Q&A Comment, Reply, Upvote, Poll Vote, and Homework Submission reject invalid IDs/names
    dana = student_client("318920105")
    assert dana.post(
        f"/api/v1/sessions/{session.session_code}/comments/",
        data=json.dumps({"student_id": "318920105", "student_name": "Dana1", "body": "Hi"}),
        content_type="application/json",
    ).status_code == 422
    assert dana.post(
        f"/api/v1/comments/{comment.id}/replies/",
        data=json.dumps({"portal": "student", "author_id": "318920105", "author_name": "Dana", "body": "Rep"}),
        content_type="application/json",
    ).status_code == 422
    bad_stu = student_client("123456789")
    assert bad_stu.post(
        f"/api/v1/comments/{comment.id}/upvote/",
        data=json.dumps({"student_id": "123456789"}),
        content_type="application/json",
    ).status_code == 403
    assert bad_stu.post(
        f"/api/v1/polls/{poll.id}/vote/",
        data=json.dumps({"student_id": "123456789", "option_id": opt_id}),
        content_type="application/json",
    ).status_code == 403
    assert dana.post(
        f"/api/v1/homework/{hw.id}/submit/",
        data=json.dumps({"student_id": "318920105", "student_name": "Dana", "code_content": "x = 1"}),
        content_type="application/json",
    ).status_code == 422


@pytest.mark.django_db
def test_tc_student_hub_two_level_courses_lessons_and_homework():
    prof = _create_lecturer("prof_hub")
    course1, session1 = _create_course_and_session(prof, "HUB1")
    course2 = Course.objects.create(lecturer=prof, code="HUB2", title="Locked Course", semester="2026-A")
    LectureSession.objects.create(course=course2, session_code="LOCK99", title="Other Lecture")

    # Closed lesson with published summary & offline Q&A in course1
    session1.summary_status = LectureSession.SummaryStatus.PUBLISHED
    session1.video_summary_published = {
        "executive_summary": "Published summary content.",
        "key_concepts": ["Indexes — Fast lookups"],
        "topic_timeline": ["00:00 — Intro: Overview"],
        "action_items": ["Complete Lab 1"],
    }
    session1.close_session()
    live_sess = LectureSession.objects.create(
        course=course1,
        session_code="LIVE88",
        title="Live Lecture Now",
        status=LectureSession.Status.ACTIVE,
    )
    hw = HomeworkAssignment.objects.create(course=course1, title="Lab 1: SQL", prompt="Write queries")

    stu = Client()
    # Invalid ID rejected
    bad_hub = stu.post("/student/", {"student_id": "2"})
    assert bad_hub.status_code == 200
    assert "Invalid Israeli ID" in bad_hub.content.decode("utf-8")

    # Roster student (Dana Levi, 318920105) enters Israeli ID on /student/
    res_id = stu.post("/student/", {"student_id": "318920105"}, follow=True)
    assert res_id.status_code == 200
    hub_html = res_id.content.decode("utf-8")
    assert "Dana Levi" in hub_html
    assert "HUB1" in hub_html
    assert "HUB2" not in hub_html
    assert f"/s/{live_sess.session_code}/?tab=checkin" not in hub_html

    # Level 2 course workspace shows lessons (Check-In for live lesson, Summary + Q&A for offline) & homework
    res_course1 = stu.get(f"/student/courses/{course1.id}/")
    assert res_course1.status_code == 200
    c1_html = res_course1.content.decode("utf-8")
    assert session1.title in c1_html
    assert f"/s/{live_sess.session_code}/?tab=checkin" in c1_html
    assert f"/s/{session1.session_code}/?tab=checkin" not in c1_html
    assert f"/s/{session1.session_code}/?tab=summary" in c1_html
    assert f"/s/{session1.session_code}/?tab=qa" in c1_html
    assert "Lab 1: SQL" in c1_html
    assert f"/homework/{hw.id}/student/" in c1_html

    # Unenrolled course remains locked on Level 2
    res_course2 = stu.get(f"/student/courses/{course2.id}/")
    assert res_course2.status_code == 200
    assert "Verify Course Access" in res_course2.content.decode("utf-8")
    assert "Other Lecture" not in res_course2.content.decode("utf-8")

    # Student opens lesson from Level 2 and posts offline Q&A using resolved identity cookie
    portal_html = stu.get(f"/s/{session1.session_code}/?tab=qa").content.decode("utf-8")
    assert 'COOKIE_SID = "318920105"' in portal_html
    assert 'COOKIE_NAME = "Dana Levi"' in portal_html
    assert f"/student/courses/{course1.id}/" in portal_html
    assert "Polls" in portal_html
    assert "Lesson Summary" in portal_html
    assert "Course Homework Portal" not in portal_html
    assert 'id="tab-hw"' not in portal_html
    assert 'if (navCheckin) navCheckin.classList.toggle("d-none", !isLive);' in portal_html
    assert 'if (navPoll) navPoll.classList.toggle("d-none", !isLive);' in portal_html
    assert 'id="checkin-done-view"' in portal_html
    assert 'id="checkin-form-wrap"' in portal_html
    assert "lastCommentsSig" in portal_html
    assert "data-comment-id" in portal_html

    # Student Check-In state hides PIN form once student is already checked in (PRESENT/LATE)
    before_chk = stu.get(
        f"/api/v1/sessions/{live_sess.session_code}/live-state/?portal=student"
    ).json()
    assert before_chk["student_checkin"]["checked_in"] is False

    AttendanceRegistrationService.set_manual_status(
        live_sess, "318920105", "Dana Levi", "PRESENT"
    )
    after_chk = stu.get(
        f"/api/v1/sessions/{live_sess.session_code}/live-state/?portal=student"
    ).json()
    assert after_chk["student_checkin"]["checked_in"] is True
    assert after_chk["student_checkin"]["status"] == "PRESENT"

    offline_q = stu.post(
        f"/api/v1/sessions/{session1.session_code}/comments/",
        data=json.dumps({"student_id": "318920105", "student_name": "Dana Levi", "category": "QUESTION", "body": "Question after class"}),
        content_type="application/json",
    )
    assert offline_q.status_code == 201
    assert offline_q.json()["session_mode"] == "OFFLINE"

    # Before submitting homework: shows no-submission message and hidden delete button
    hw_before_sub = stu.get(f"/homework/{hw.id}/student/").content.decode("utf-8")
    assert "You have not submitted this assignment yet. Your score and feedback will be shown here once you submit and your lecturer runs batch review." in hw_before_sub
    assert "Enter your Student ID &amp; Full Name and click" not in hw_before_sub
    assert 'id="delete-hw-sub-btn" class="btn btn-outline-danger w-100 mt-2 d-none"' in hw_before_sub

    # Submitting homework marks it Submitted in green and shows waiting message + delete button on /homework/<id>/student/
    sub_res = stu.post(
        f"/api/v1/homework/{hw.id}/submit/",
        data=json.dumps({"student_id": "318920105", "student_name": "Dana Levi", "code_content": "SELECT 1;"}),
        content_type="application/json",
    )
    assert sub_res.status_code == 201
    c1_after_sub = stu.get(f"/student/courses/{course1.id}/").content.decode("utf-8")
    assert '<span class="sc-pill sc-pill-success">Submitted</span>' in c1_after_sub

    hw_after_sub = stu.get(f"/homework/{hw.id}/student/").content.decode("utf-8")
    assert "Submission received. Your grade and feedback will appear once your lecturer grades the assignment." in hw_after_sub
    assert "Enter your Student ID &amp; Full Name and click" not in hw_after_sub
    assert "fetchMyReview(true)" in hw_after_sub
    assert 'id="hw-sid" value="318920105"' in hw_after_sub
    assert 'id="hw-name" value="Dana Levi"' in hw_after_sub
    assert "readonly" in hw_after_sub
    assert 'document.getElementById("hw-github").value = "";' in hw_after_sub
    assert 'document.getElementById("hw-code").value = "";' in hw_after_sub
    assert 'id="delete-hw-sub-btn" class="btn btn-outline-danger w-100 mt-2 "' in hw_after_sub

    # Deleting student submission removes it and resets status to Not Submitted
    del_sub = stu.post(
        f"/api/v1/homework/{hw.id}/delete-submission/",
        data=json.dumps({"student_id": "318920105"}),
        content_type="application/json",
    )
    assert del_sub.status_code == 200
    assert del_sub.json()["deleted"] is True
    assert HomeworkSubmission.objects.filter(assignment=hw, student_id="318920105").count() == 0
    c1_after_del = stu.get(f"/student/courses/{course1.id}/").content.decode("utf-8")
    assert "Not Submitted" in c1_after_del
    assert '<span class="sc-pill sc-pill-success">Submitted</span>' not in c1_after_del

    # Change ID clears identity and removes course list
    res_clear = stu.post("/student/", {"action": "clear"}, follow=True)
    assert res_clear.status_code == 200
    assert "HUB1" not in res_clear.content.decode("utf-8")


@pytest.mark.django_db
def test_tc_hw_deadline_edit_and_delete():
    prof = _create_lecturer("prof_hw_crud")
    other_prof = _create_lecturer("prof_hw_other")
    course, _ = _create_course_and_session(prof, "HWCRUD")

    prof_client = Client()
    prof_client.force_login(prof)

    # 1. Create assignment with paired future due_date + default 23:59 due_time
    r_due = prof_client.post(
        f"/lecturer/courses/{course.id}/homework/create/",
        {
            "title": "Lab With Deadline",
            "prompt": "Solve exercises 1-3",
            "due_date": "2027-11-30",
        },
    )
    assert r_due.status_code == 302
    hw1 = HomeworkAssignment.objects.get(course=course, title="Lab With Deadline")
    assert hw1.due_at is not None

    # Past deadline is rejected on creation
    r_past = prof_client.post(
        f"/lecturer/courses/{course.id}/homework/create/",
        {
            "title": "Lab Past Deadline",
            "prompt": "Should fail",
            "due_date": "2020-01-01",
            "due_time": "23:59",
        },
        follow=True,
    )
    assert r_past.status_code == 200
    assert "Deadline must be in the future." in r_past.content.decode("utf-8")
    assert not HomeworkAssignment.objects.filter(course=course, title="Lab Past Deadline").exists()

    # 2. Create assignment with no_deadline checkbox checked -> due_at stored as None
    r_none = prof_client.post(
        f"/lecturer/courses/{course.id}/homework/create/",
        {
            "title": "Lab No Deadline",
            "prompt": "Open practice",
            "no_deadline": "1",
            "due_date": "2027-11-30",
            "due_time": "23:59",
        },
    )
    assert r_none.status_code == 302
    hw2 = HomeworkAssignment.objects.get(course=course, title="Lab No Deadline")
    assert hw2.due_at is None

    # Verify course detail, lecturer homework detail, & student views show deadlines and Edit/Delete controls
    cd_html = prof_client.get(f"/lecturer/courses/{course.id}/").content.decode("utf-8")
    assert "Due: 30/11/2027 23:59" in cd_html
    assert "No Deadline" in cd_html
    assert 'name="due_date"' in cd_html
    assert 'name="due_time"' in cd_html
    assert f'id="edit-hw-{hw1.id}"' in cd_html
    assert f"/lecturer/homework/{hw1.id}/delete/" in cd_html

    detail_html = prof_client.get(f"/lecturer/homework/{hw1.id}/").content.decode("utf-8")
    assert "Due: 30/11/2027 23:59" in detail_html
    assert 'id="edit-hw-detail"' in detail_html
    assert 'name="next" value="detail"' in detail_html
    assert f"/lecturer/homework/{hw1.id}/delete/" in detail_html

    stu = Client()
    stu.post("/student/", {"student_id": "318920105"})
    sc_html = stu.get(f"/student/courses/{course.id}/").content.decode("utf-8")
    assert "Due: 30/11/2027 23:59" in sc_html
    assert "No Deadline" in sc_html

    # 3. Edit assignment title, prompt, and clear then update deadline (course detail + detail redirect)
    r_edit = prof_client.post(
        f"/lecturer/homework/{hw1.id}/edit/",
        {
            "title": "Lab Edited",
            "prompt": "Updated rubric",
            "no_deadline": "1",
        },
    )
    assert r_edit.status_code == 302
    assert r_edit["Location"].endswith(f"/lecturer/courses/{course.id}/")
    hw1.refresh_from_db()
    assert hw1.title == "Lab Edited"
    assert hw1.prompt == "Updated rubric"
    assert hw1.due_at is None

    r_edit_detail = prof_client.post(
        f"/lecturer/homework/{hw1.id}/edit/",
        {
            "next": "detail",
            "title": "Lab Edited Again",
            "prompt": "Updated rubric 2",
            "due_date": "2027-12-05",
            "due_time": "18:30",
        },
    )
    assert r_edit_detail.status_code == 302
    assert r_edit_detail["Location"].endswith(f"/lecturer/homework/{hw1.id}/")
    hw1.refresh_from_db()
    assert hw1.due_at is not None

    # Past deadline rejected on detail edit and redirects back to detail page
    r_edit_past = prof_client.post(
        f"/lecturer/homework/{hw1.id}/edit/",
        {
            "next": "detail",
            "title": "Lab Edited Past",
            "prompt": "Updated rubric 3",
            "due_date": "2020-01-01",
            "due_time": "10:00",
        },
    )
    assert r_edit_past.status_code == 302
    assert r_edit_past["Location"].endswith(f"/lecturer/homework/{hw1.id}/")
    hw1.refresh_from_db()
    assert hw1.title == "Lab Edited Again"

    # Other lecturer cannot edit or delete
    other_client = Client()
    other_client.force_login(other_prof)
    assert other_client.post(f"/lecturer/homework/{hw1.id}/edit/", {"title": "Hack", "prompt": "X"}).status_code == 404
    assert other_client.post(f"/lecturer/homework/{hw1.id}/delete/").status_code == 404

    # 4. Past-due deadline blocks submission & deletion and shows missed-deadline message
    hw1.due_at = timezone.now() - timedelta(hours=2)
    hw1.save(update_fields=["due_at"])
    assert hw1.is_past_due is True

    stu_hw_past = stu.get(f"/homework/{hw1.id}/student/").content.decode("utf-8")
    assert "Deadline passed without submission." in stu_hw_past
    assert "Submit Homework" not in stu_hw_past

    stu_course_past = stu.get(f"/student/courses/{course.id}/").content.decode("utf-8")
    assert "Deadline Passed Without Submission" in stu_course_past

    r_sub_past = stu.post(
        f"/api/v1/homework/{hw1.id}/submit/",
        data=json.dumps({"student_id": "318920105", "student_name": "Dana Levi", "code_content": "x = 1"}),
        content_type="application/json",
    )
    assert r_sub_past.status_code == 422
    assert r_sub_past.json()["detail"] == "The submission deadline for this assignment has passed."
    assert HomeworkSubmission.objects.filter(assignment=hw1, student_id="318920105").count() == 0

    # Existing submission is preserved and cannot be deleted once deadline passes
    HomeworkSubmission.objects.create(
        assignment=hw1,
        student_id="318920105",
        student_name="Dana Levi",
        submission_type=HomeworkSubmission.SubmissionType.FILE_OR_TEXT,
        code_content="submitted before cutoff",
    )
    r_del_past = stu.post(
        f"/api/v1/homework/{hw1.id}/delete-submission/",
        data=json.dumps({"student_id": "318920105"}),
        content_type="application/json",
    )
    assert r_del_past.status_code == 422
    assert r_del_past.json()["detail"] == "The submission deadline for this assignment has passed."
    assert HomeworkSubmission.objects.filter(assignment=hw1, student_id="318920105").count() == 1

    # 5. Delete assignment removes it cleanly
    r_del = prof_client.post(f"/lecturer/homework/{hw2.id}/delete/")
    assert r_del.status_code == 302
    assert not HomeworkAssignment.objects.filter(pk=hw2.id).exists()


def _run_settings_probe(env_overrides: dict[str, str]) -> subprocess.CompletedProcess:
    env = {"PATH": os.environ.get("PATH", "")}
    env.update(env_overrides)
    return subprocess.run(
        [
            sys.executable,
            "-c",
            "import smartclass.settings as s; print(s.DEBUG, s.SESSION_COOKIE_SECURE)",
        ],
        cwd=django_settings.BASE_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_settings_debug_off_without_secret_key_refuses_to_start():
    result = _run_settings_probe({})
    assert result.returncode != 0
    assert "SECRET_KEY" in result.stderr


def test_settings_debug_off_with_secret_key_uses_secure_cookies():
    result = _run_settings_probe({"SECRET_KEY": "test-secret-key-not-real"})
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False True"


def test_settings_debug_on_without_secret_key_uses_dev_key_and_insecure_cookies():
    result = _run_settings_probe({"DEBUG": "True"})
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "True False"


@pytest.mark.django_db
def test_tc_sec_cookie_identify_sets_secure_student_cookie(settings):
    settings.SESSION_COOKIE_SECURE = True
    lecturer = _create_lecturer("prof_secure_cookie")
    _course, session = _create_course_and_session(lecturer, code="CS_SEC")
    client = Client()
    res = client.post(
        f"/api/v1/sessions/{session.session_code}/identify/",
        data=json.dumps({"student_id": "318920105"}),
        content_type="application/json",
    )
    assert res.status_code == 200
    morsel = res.cookies["smartclass_student_id"]
    assert morsel["secure"] is True
    assert morsel["httponly"] is True


# ---------------------------------------------------------------------------
# Student identity comes only from the signed cookie (FR-030)
# ---------------------------------------------------------------------------

DANA, NOAM = "318920105", "318920204"


def _post_json(client, url, payload):
    return client.post(url, data=json.dumps(payload), content_type="application/json")


@pytest.mark.django_db
def test_identity_request_id_ignored_in_comment_reply_and_upvote():
    course, session = _create_course_and_session(_create_lecturer("prof_ident_qa"), "IDQA")
    dana = student_client(DANA)

    r = _post_json(dana, f"/api/v1/sessions/{session.session_code}/comments/?student_id={NOAM}",
                   {"student_id": NOAM, "student_name": "Dana Levi", "body": "Mine?"})
    assert r.status_code == 201
    comment = Comment.objects.get(pk=r.json()["id"])
    assert comment.student_id == DANA

    r = _post_json(dana, f"/api/v1/comments/{comment.id}/replies/",
                   {"portal": "student", "author_id": NOAM, "student_id": NOAM,
                    "author_name": "Dana Levi", "body": "Reply"})
    assert r.status_code == 201
    assert comment.replies.get().author_id == DANA

    url = f"/api/v1/comments/{comment.id}/upvote/"
    assert _post_json(dana, url, {"student_id": NOAM}).status_code == 200
    # A second "other" ID is still Dana voting twice; Noam's own vote is untouched.
    assert _post_json(dana, url, {"student_id": "318920303"}).status_code == 409
    assert _post_json(student_client(NOAM), url, {}).status_code == 200

    # Without a cookie, an ID in the request grants nothing.
    assert _post_json(Client(), url, {"student_id": "318920303"}).status_code == 403
    assert _post_json(Client(), f"/api/v1/comments/{comment.id}/replies/",
                      {"author_id": DANA, "body": "Spoof"}).status_code == 403


@pytest.mark.django_db
def test_identity_lecturer_reply_and_student_view_selected_by_portal():
    lecturer = _create_lecturer("prof_ident_portal")
    course, session = _create_course_and_session(lecturer, "IDPT")
    comment = ClassroomInteractionService.post_comment(session, DANA, "Dana Levi", "QUESTION", "Q?")
    both = student_client(NOAM)
    both.force_login(lecturer)
    url = f"/api/v1/comments/{comment.id}/replies/"

    r = _post_json(both, url, {"author_id": DANA, "body": "As lecturer"})
    assert r.status_code == 201
    assert r.json()["author_role"] == "LECTURER"
    r = _post_json(both, url, {"portal": "student", "author_name": "Noam Cohen", "body": "As student"})
    assert r.status_code == 201
    assert r.json()["author_role"] == "STUDENT"
    assert comment.replies.get(body="As student").author_id == NOAM

    state_url = f"/api/v1/sessions/{session.session_code}/live-state/?student_id={DANA}"
    assert both.get(state_url).json()["student_access"]["status"] == "LECTURER"
    as_student = both.get(state_url + "&portal=student").json()
    assert as_student["student_access"]["student_id"] == NOAM
    assert "qr_token" not in as_student


@pytest.mark.django_db
def test_identity_request_id_ignored_in_poll_vote_and_live_state():
    course, session = _create_course_and_session(_create_lecturer("prof_ident_poll"), "IDPL")
    poll = ClassroomInteractionService.launch_poll(session, preset_type="YESNO", question="Ok?")
    opt_id = poll.options.first().id
    dana = student_client(DANA)

    r = _post_json(dana, f"/api/v1/polls/{poll.id}/vote/?student_id={NOAM}",
                   {"student_id": NOAM, "option_id": opt_id})
    assert r.status_code == 201
    assert [v.student_id for v in PollVote.objects.filter(poll=poll)] == [DANA]

    base = f"/api/v1/sessions/{session.session_code}/live-state/?portal=student"
    state = dana.get(f"{base}&student_id={NOAM}").json()
    assert state["student_access"]["student_id"] == DANA
    anon = Client().get(f"{base}&student_id={DANA}").json()
    assert anon["student_access"]["status"] == "UNIDENTIFIED"
    assert anon["active_poll"] is None

    forged = Client()
    forged.cookies["smartclass_student_id"] = DANA
    assert forged.get(base).json()["student_access"]["status"] == "UNIDENTIFIED"


@pytest.mark.django_db
def test_identity_request_id_ignored_in_homework_review_submit_and_delete():
    course, _ = _create_course_and_session(_create_lecturer("prof_ident_hw"), "IDHW")
    hw = HomeworkAssignment.objects.create(course=course, title="HW", prompt="Build")
    noam_sub = HomeworkSubmission.objects.create(
        assignment=hw, student_id=NOAM, student_name="Noam Cohen",
        submission_type=HomeworkSubmission.SubmissionType.FILE_OR_TEXT,
        code_content="noam work", score=77, qualitative_feedback="Noam only feedback",
    )
    dana = student_client(DANA)
    review = f"/api/v1/homework/{hw.id}/my-review/?student_id={NOAM}"
    delete = f"/api/v1/homework/{hw.id}/delete-submission/"

    # Dana has nothing yet: she must get neither Noam's grade nor his submission.
    r = dana.get(review)
    assert r.status_code == 404
    assert "Noam only feedback" not in r.content.decode("utf-8")
    assert Client().get(review).status_code == 403
    assert _post_json(dana, delete, {"student_id": NOAM}).status_code == 404
    assert _post_json(Client(), delete, {"student_id": NOAM}).status_code == 403

    r = _post_json(dana, f"/api/v1/homework/{hw.id}/submit/",
                   {"student_id": NOAM, "student_name": "Dana Levi", "code_content": "dana work"})
    assert r.status_code == 201
    assert r.json()["student_id"] == DANA
    r = dana.post(f"/api/v1/homework/{hw.id}/submit/", {
        "student_id": NOAM, "student_name": "Dana Levi",
        "file": SimpleUploadedFile("a.py", b"dana file"),
    })
    assert r.json()["student_id"] == DANA
    noam_sub.refresh_from_db()
    assert noam_sub.code_content == "noam work"

    mine = dana.get(review).json()
    assert mine["student_id"] == DANA
    assert mine["score"] is None

    assert _post_json(dana, delete, {"student_id": NOAM}).status_code == 200
    assert [s.student_id for s in hw.submissions.all()] == [NOAM]


@pytest.mark.django_db
def test_identity_request_id_ignored_on_student_pages_and_attachment():
    course, _ = _create_course_and_session(_create_lecturer("prof_ident_pages"), "IDPG")
    hw = HomeworkAssignment.objects.create(
        course=course, title="Hidden brief", prompt="Secret prompt",
        attachment_name="b.txt", attachment_content_type="text/plain", attachment_data=b"x",
    )
    anon = Client()
    page = anon.get(f"/student/courses/{course.id}/?student_id={DANA}").content.decode("utf-8")
    assert "Verify Course Access" in page
    page = anon.get(f"/homework/{hw.id}/student/?student_id={DANA}").content.decode("utf-8")
    assert "Secret prompt" not in page
    assert anon.get(f"/homework/{hw.id}/attachment/?portal=student&student_id={DANA}").status_code == 403
