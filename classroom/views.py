from datetime import datetime
import json
import secrets
from urllib.parse import quote, unquote
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.signing import BadSignature
from django.db import connection
from django.db.models import Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from classroom.models import (
    AttendanceRecord,
    Comment,
    Course,
    CourseRosterEntry,
    HomeworkAssignment,
    HomeworkSubmission,
    LectureSession,
    Poll,
)
from classroom.services import (
    AttendanceRegistrationService,
    AttendanceTokenService,
    ClassroomInteractionService,
    ForbiddenProblemError,
    GeminiAIService,
    HomeworkDocService,
    NotFoundProblemError,
    PhotoHeadcountService,
    ProblemDetailsErrorHandler,
    RosterService,
    SmartClassError,
    SpreadsheetExportService,
    StudentIdentityValidator,
    ValidationProblemError,
)


def _json_body(request) -> dict:
    if request.content_type and "application/json" in request.content_type:
        if not request.body:
            return {}
        try:
            return json.loads(request.body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise ValidationProblemError(f"Malformed JSON body: {exc}") from exc
    return request.POST.dict()


def _require_course_lecturer(request, course: Course) -> None:
    if not request.user.is_authenticated:
        raise ForbiddenProblemError("Lecturer authentication is required.")
    if course.lecturer_id != request.user.id:
        raise ForbiddenProblemError(
            "You do not have permission to access another lecturer's course."
        )


def _get_session_or_404(code: str) -> LectureSession:
    session = (
        LectureSession.objects.select_related("course", "course__lecturer")
        .filter(session_code=str(code or "").strip().upper())
        .first()
    )
    if session is None:
        raise NotFoundProblemError(f"Lecture session '{code}' was not found.")
    return session


def _handle_api_error(exc: SmartClassError, request) -> JsonResponse:
    return ProblemDetailsErrorHandler.to_response(exc, request=request)


STUDENT_COOKIE_NAME = "smartclass_student_id"
STUDENT_NAME_COOKIE_NAME = "smartclass_student_name"
STUDENT_FIRST_QR_COOKIE = "smartclass_first_qr"


def _set_student_cookie(
    response: HttpResponse, student_id: str, student_name: str | None = None
) -> None:
    sid = str(student_id or "").strip()
    if sid:
        response.set_signed_cookie(
            STUDENT_COOKIE_NAME,
            sid,
            httponly=True,
            samesite="Lax",
            max_age=86400 * 30,
        )
    if student_name is not None:
        sname = str(student_name).strip()
        if sname:
            response.set_signed_cookie(
                STUDENT_NAME_COOKIE_NAME,
                quote(sname, safe=""),
                httponly=True,
                samesite="Lax",
                max_age=86400 * 30,
            )
        else:
            response.delete_cookie(STUDENT_NAME_COOKIE_NAME)


def _clear_student_cookies(response: HttpResponse) -> None:
    response.delete_cookie(STUDENT_COOKIE_NAME)
    response.delete_cookie(STUDENT_NAME_COOKIE_NAME)


def _get_saved_student_identity(request) -> tuple[str, str]:
    try:
        sid = str(request.get_signed_cookie(STUDENT_COOKIE_NAME, default="")).strip()
    except BadSignature:
        sid = ""
    try:
        raw_name = str(
            request.get_signed_cookie(STUDENT_NAME_COOKIE_NAME, default="")
        ).strip()
        sname = unquote(raw_name).strip() if raw_name else ""
    except BadSignature:
        sname = ""
    return sid, sname


def _get_student_id_from_request(request, data: dict | None = None) -> str:
    if data and isinstance(data, dict) and "student_id" in data:
        return str(data.get("student_id") or "").strip()
    if "student_id" in request.GET:
        return str(request.GET.get("student_id") or "").strip()
    if "student_id" in request.POST:
        return str(request.POST.get("student_id") or "").strip()
    try:
        return str(request.get_signed_cookie(STUDENT_COOKIE_NAME, default="")).strip()
    except BadSignature:
        return ""


def _is_course_lecturer(request, course: Course) -> bool:
    return bool(
        request.user.is_authenticated and course.lecturer_id == request.user.id
    )


def _student_session_access_details(
    session: LectureSession, student_id: str
) -> tuple[bool, str, str]:
    sid = StudentIdentityValidator.normalize_id_for_lookup(student_id)
    if not sid:
        return (
            False,
            "UNIDENTIFIED",
            "Enter your Student ID above or complete check-in to access class features.",
        )

    record = AttendanceRecord.objects.filter(session=session, student_id=sid).first()
    if record is not None:
        if record.approval_status == AttendanceRecord.ApprovalStatus.REJECTED:
            return (
                False,
                "REJECTED",
                "Your check-in for this session was rejected by the lecturer.",
            )
        if record.approval_status == AttendanceRecord.ApprovalStatus.APPROVED:
            return (True, "APPROVED", "Access granted.")

    if CourseRosterEntry.objects.filter(course=session.course, student_id=sid).exists():
        return (True, "ROSTER", "Access granted via course roster.")

    if (
        record is not None
        and record.approval_status == AttendanceRecord.ApprovalStatus.PENDING
    ):
        return (
            False,
            "PENDING",
            "Check-in recorded and awaiting lecturer approval. Q&A, Polls, Summary, and Homework unlock once approved.",
        )

    return (
        False,
        "NOT_ENROLLED",
        "Student ID not found on the course roster. Complete Check-In below to request lecturer approval.",
    )


def _student_course_access_details(
    course: Course, student_id: str
) -> tuple[bool, str, str]:
    sid = StudentIdentityValidator.normalize_id_for_lookup(student_id)
    if not sid:
        return (
            False,
            "UNIDENTIFIED",
            "Enter your Student ID to verify enrollment or session approval for this course.",
        )

    if CourseRosterEntry.objects.filter(course=course, student_id=sid).exists():
        return (True, "ROSTER", "Access granted via course roster.")

    course_records = AttendanceRecord.objects.filter(
        session__course=course, student_id=sid
    )
    if course_records.filter(
        approval_status=AttendanceRecord.ApprovalStatus.APPROVED
    ).exists():
        return (True, "APPROVED", "Access granted via lecturer approval.")

    if course_records.filter(
        approval_status=AttendanceRecord.ApprovalStatus.PENDING
    ).exists():
        return (
            False,
            "PENDING",
            "Your attendance check-in is still pending lecturer approval for this course.",
        )

    if course_records.filter(
        approval_status=AttendanceRecord.ApprovalStatus.REJECTED
    ).exists():
        return (
            False,
            "REJECTED",
            "Your attendance request for this course was rejected by the lecturer.",
        )

    return (
        False,
        "NOT_ENROLLED",
        "Student ID is not on the course roster and has not been approved in any session.",
    )


def _require_session_student_access(
    request, session: LectureSession, student_id: str, *, allow_lecturer: bool = False
) -> None:
    if allow_lecturer and _is_course_lecturer(request, session.course):
        return
    allowed, _, message = _student_session_access_details(session, student_id)
    if not allowed:
        raise ForbiddenProblemError(message)


def _require_course_student_access(
    request, course: Course, student_id: str, *, allow_lecturer: bool = False
) -> None:
    if allow_lecturer and _is_course_lecturer(request, course):
        return
    allowed, _, message = _student_course_access_details(course, student_id)
    if not allowed:
        raise ForbiddenProblemError(message)


def _build_attendance_rows_json(session: LectureSession, search_q: str = "", status_filter: str = "all") -> list[dict]:
    roster = {
        e.student_id: e
        for e in CourseRosterEntry.objects.filter(course=session.course)
    }
    records = list(
        AttendanceRecord.objects.filter(session=session).order_by(
            "approval_status", "checked_in_at", "student_id"
        )
    )
    rec_map = {r.student_id: r for r in records}
    rows = []

    for rec in records:
        rows.append(
            {
                "record_id": rec.id,
                "student_id": rec.student_id,
                "student_name": rec.student_name,
                "status": rec.status,
                "approval_status": rec.approval_status,
                "not_on_roster": rec.not_on_roster,
                "check_in_method": rec.check_in_method,
                "checked_in_at": rec.checked_in_at.isoformat(),
            }
        )
    for sid, entry in roster.items():
        if sid not in rec_map:
            rows.append(
                {
                    "record_id": None,
                    "student_id": entry.student_id,
                    "student_name": entry.full_name,
                    "status": AttendanceRecord.Status.ABSENT,
                    "approval_status": AttendanceRecord.ApprovalStatus.APPROVED,
                    "not_on_roster": False,
                    "check_in_method": "-",
                    "checked_in_at": None,
                }
            )

    q_low = search_q.strip().lower()
    if q_low:
        rows = [
            r
            for r in rows
            if q_low in r["student_id"].lower()
            or q_low in r["student_name"].lower()
        ]

    f_low = status_filter.strip().lower()
    if f_low == "present":
        rows = [r for r in rows if r["status"] == AttendanceRecord.Status.PRESENT]
    elif f_low == "late":
        rows = [r for r in rows if r["status"] == AttendanceRecord.Status.LATE]
    elif f_low == "absent":
        rows = [r for r in rows if r["status"] == AttendanceRecord.Status.ABSENT]
    elif f_low == "not_on_roster":
        rows = [r for r in rows if r["not_on_roster"] or r["approval_status"] == AttendanceRecord.ApprovalStatus.PENDING]
    return rows


# ---------------------------------------------------------------------------
# Health & Public Entry Views
# ---------------------------------------------------------------------------


@require_GET
def healthz_view(request):
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return JsonResponse({"status": "ok", "database": "postgresql"})


def home_view(request):
    join_error = ""
    entered_code = ""
    if request.method == "POST":
        entered_code = request.POST.get("session_code", "").strip().upper()
        if entered_code:
            if LectureSession.objects.filter(session_code=entered_code).exists():
                return redirect("student_portal", code=entered_code)
            join_error = f"Session code '{entered_code}' was not found. Please check the code shown on the classroom screen."
    return render(
        request,
        "classroom/home.html",
        {"join_error": join_error, "entered_code": entered_code},
    )


def lecturer_register_view(request):
    return render(request, "classroom/register.html", status=403)


# ---------------------------------------------------------------------------
# Lecturer Dashboard Views
# ---------------------------------------------------------------------------


@login_required
def lecturer_dashboard_view(request):
    course_error = ""
    form_values = {"code": "", "title": "", "semester": "2026-A"}
    if request.method == "POST":
        code = request.POST.get("code", "").strip().upper()
        title = request.POST.get("title", "").strip()
        semester = request.POST.get("semester", "2026-A").strip() or "2026-A"
        form_values = {"code": code, "title": title, "semester": semester}
        if not code or not title:
            course_error = "Both Course Code and Course Title are required."
        elif Course.objects.filter(
            lecturer=request.user, code=code, semester=semester
        ).exists():
            course_error = (
                f"Course '{code}' ({semester}) already exists. "
                "Use a different Course Code or Semester, or open the existing course."
            )
        else:
            course = Course.objects.create(
                lecturer=request.user,
                code=code,
                title=title,
                semester=semester,
            )
            return redirect("course_detail", course_id=course.id)
    courses = Course.objects.filter(lecturer=request.user).prefetch_related(
        "sessions", "roster_entries", "assignments"
    )
    return render(
        request,
        "classroom/lecturer_dashboard.html",
        {
            "courses": courses,
            "course_error": course_error,
            "form_values": form_values,
        },
    )


@login_required
@require_POST
def delete_course_view(request, course_id: int):
    course = get_object_or_404(Course, pk=course_id, lecturer=request.user)
    course.delete()
    return redirect("lecturer_dashboard")


@login_required
def course_detail_view(request, course_id: int):
    course = get_object_or_404(Course, pk=course_id, lecturer=request.user)
    sessions = course.sessions.all()
    roster = course.roster_entries.all()
    assignments = course.assignments.all()
    return render(
        request,
        "classroom/course_detail.html",
        {
            "course": course,
            "sessions": sessions,
            "roster": roster,
            "assignments": assignments,
        },
    )


@login_required
@require_POST
def create_session_view(request, course_id: int):
    course = get_object_or_404(Course, pk=course_id, lecturer=request.user)
    title = request.POST.get("title", "").strip() or "Lecture Session"
    try:
        late_cutoff = max(0, int(request.POST.get("late_cutoff_minutes", "15")))
    except ValueError:
        late_cutoff = 15
    session = LectureSession.objects.create(
        course=course,
        title=title,
        late_cutoff_minutes=late_cutoff,
        status=LectureSession.Status.CLOSED,
    )
    return redirect("lecturer_session", code=session.session_code)


@login_required
@require_POST
def delete_session_view(request, code: str):
    session = get_object_or_404(
        LectureSession.objects.select_related("course"),
        session_code=code.strip().upper(),
        course__lecturer=request.user,
    )
    course_id = session.course_id
    session_title = session.title
    session_code = session.session_code
    session.delete()
    messages.success(
        request, f"Deleted lecture session '{session_title}' ({session_code})."
    )
    return redirect("course_detail", course_id=course_id)


def _parse_homework_due_at(post_data) -> datetime | None:
    if post_data.get("no_deadline"):
        return None
    raw_date = str(post_data.get("due_date", "")).strip()
    raw_time = str(post_data.get("due_time", "")).strip()
    if raw_date:
        raw_due = f"{raw_date}T{raw_time or '23:59'}"
    else:
        raw_due = str(post_data.get("due_at", "")).strip()
    if not raw_due:
        return None
    try:
        dt = datetime.fromisoformat(raw_due)
    except ValueError as exc:
        raise ValidationProblemError("Invalid deadline date/time format.") from exc
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt, timezone.get_current_timezone())
    if dt <= timezone.now():
        raise ValidationProblemError("Deadline must be in the future.")
    return dt


@login_required
@require_POST
def create_homework_view(request, course_id: int):
    course = get_object_or_404(Course, pk=course_id, lecturer=request.user)
    title = request.POST.get("title", "").strip()
    prompt = request.POST.get("prompt", "").strip()
    uploaded = request.FILES.get("assignment_file")
    if not title:
        messages.error(request, "Assignment Title is required.")
        return redirect("course_detail", course_id=course.id)
    if not prompt and not uploaded:
        messages.error(
            request,
            "Provide either Prompt & Rubric text or upload an assignment document (PDF, PowerPoint, Word, TXT/MD).",
        )
        return redirect("course_detail", course_id=course.id)

    try:
        due_at = _parse_homework_due_at(request.POST)
        parsed_doc = (
            HomeworkDocService.parse_uploaded_document(uploaded) if uploaded else None
        )
    except SmartClassError as exc:
        messages.error(request, exc.detail)
        return redirect("course_detail", course_id=course.id)

    hw = HomeworkAssignment(course=course, title=title, prompt=prompt, due_at=due_at)
    if parsed_doc is not None:
        HomeworkDocService.apply_attachment(hw, parsed_doc, save=False)
    hw.save()
    return redirect("lecturer_homework", hw_id=hw.id)


@login_required
@require_POST
def edit_homework_view(request, hw_id: int):
    hw = get_object_or_404(
        HomeworkAssignment.objects.select_related("course"),
        pk=hw_id,
        course__lecturer=request.user,
    )
    redirect_response = (
        redirect("lecturer_homework", hw_id=hw.id)
        if request.POST.get("next", "").strip() == "detail"
        else redirect("course_detail", course_id=hw.course_id)
    )
    title = request.POST.get("title", "").strip()
    prompt = request.POST.get("prompt", "").strip()
    uploaded = request.FILES.get("assignment_file")
    if not title:
        messages.error(request, "Assignment Title is required.")
        return redirect_response
    if not prompt and not uploaded and not hw.has_attachment:
        messages.error(
            request,
            "Provide either Prompt & Rubric text or keep/upload an assignment document.",
        )
        return redirect_response

    try:
        due_at = _parse_homework_due_at(request.POST)
        parsed_doc = (
            HomeworkDocService.parse_uploaded_document(uploaded) if uploaded else None
        )
    except SmartClassError as exc:
        messages.error(request, exc.detail)
        return redirect_response

    hw.title = title
    hw.prompt = prompt
    hw.due_at = due_at
    if parsed_doc is not None:
        HomeworkDocService.apply_attachment(hw, parsed_doc, save=False)
    hw.save()
    messages.success(request, f"Updated assignment '{hw.title}'.")
    return redirect_response


@login_required
@require_POST
def delete_homework_view(request, hw_id: int):
    hw = get_object_or_404(
        HomeworkAssignment.objects.select_related("course"),
        pk=hw_id,
        course__lecturer=request.user,
    )
    course_id = hw.course_id
    hw_title = hw.title
    hw.delete()
    messages.success(request, f"Deleted assignment '{hw_title}'.")
    return redirect("course_detail", course_id=course_id)


@login_required
@require_POST
def update_homework_attachment_view(request, hw_id: int):
    hw = get_object_or_404(
        HomeworkAssignment.objects.select_related("course"),
        pk=hw_id,
        course__lecturer=request.user,
    )
    action = request.POST.get("action", "upload").strip().lower()
    if action == "remove":
        if not hw.prompt.strip():
            messages.error(
                request,
                "Cannot remove the assignment document because no text prompt is set. Upload a replacement file instead.",
            )
            return redirect("lecturer_homework", hw_id=hw.id)
        HomeworkDocService.clear_attachment(hw)
        messages.success(request, "Assignment document removed.")
        return redirect("lecturer_homework", hw_id=hw.id)

    uploaded = request.FILES.get("assignment_file")
    try:
        parsed_doc = HomeworkDocService.parse_uploaded_document(uploaded)
    except SmartClassError as exc:
        messages.error(request, exc.detail)
        return redirect("lecturer_homework", hw_id=hw.id)

    HomeworkDocService.apply_attachment(hw, parsed_doc)
    messages.success(request, f"Attached '{hw.attachment_name}' to assignment.")
    return redirect("lecturer_homework", hw_id=hw.id)


@require_GET
def homework_attachment_view(request, hw_id: int):
    hw = get_object_or_404(
        HomeworkAssignment.objects.select_related("course"), pk=hw_id
    )
    portal_mode = request.GET.get("portal", "").strip().lower()
    is_lecturer = (
        portal_mode != "student"
        and "student_id" not in request.GET
        and _is_course_lecturer(request, hw.course)
    )
    if not is_lecturer:
        sid = _get_student_id_from_request(request)
        allowed, _, message = _student_course_access_details(hw.course, sid)
        if not allowed:
            return _handle_api_error(ForbiddenProblemError(message), request)
    if not hw.has_attachment:
        raise Http404("This assignment has no attached document.")
    force_download = request.GET.get("download") == "1"
    as_attachment = force_download or not hw.is_inline_viewable
    resp = HttpResponse(
        bytes(hw.attachment_data),
        content_type=hw.attachment_content_type or "application/octet-stream",
    )
    resp["Content-Disposition"] = HomeworkDocService.build_content_disposition(
        hw.attachment_name, as_attachment=as_attachment
    )
    resp["X-Content-Type-Options"] = "nosniff"
    resp["Cache-Control"] = "private, no-store"
    return resp


@login_required
def lecturer_session_view(request, code: str):
    session = get_object_or_404(
        LectureSession.objects.select_related("course"),
        session_code=code.strip().upper(),
        course__lecturer=request.user,
    )
    return render(
        request,
        "classroom/lecturer_session.html",
        {
            "session": session,
            "course": session.course,
        },
    )


@login_required
@require_POST
def toggle_session_status_view(request, code: str):
    session = get_object_or_404(
        LectureSession.objects.select_related("course"),
        session_code=code.strip().upper(),
        course__lecturer=request.user,
    )
    if session.is_active():
        session.close_session()
    else:
        session.reopen_session()
    return redirect("lecturer_session", code=session.session_code)


@login_required
@require_POST
def update_late_cutoff_view(request, code: str):
    session = get_object_or_404(
        LectureSession.objects.select_related("course"),
        session_code=code.strip().upper(),
        course__lecturer=request.user,
    )
    try:
        late_cutoff = max(0, int(request.POST.get("late_cutoff_minutes", "15")))
    except ValueError:
        late_cutoff = session.late_cutoff_minutes
    session.late_cutoff_minutes = late_cutoff
    session.save(update_fields=["late_cutoff_minutes"])
    messages.success(
        request, f"Late cutoff updated to {late_cutoff} minutes."
    )
    return redirect("lecturer_session", code=session.session_code)


@login_required
def projector_view(request, code: str):
    session = get_object_or_404(
        LectureSession.objects.select_related("course"),
        session_code=code.strip().upper(),
        course__lecturer=request.user,
    )
    site_url = request.build_absolute_uri("/").rstrip("/")
    return render(
        request,
        "classroom/projector.html",
        {"session": session, "course": session.course, "site_url": site_url},
    )


@login_required
def lecturer_hud_view(request, code: str):
    session = get_object_or_404(
        LectureSession.objects.select_related("course"),
        session_code=code.strip().upper(),
        course__lecturer=request.user,
    )
    site_url = request.build_absolute_uri("/").rstrip("/")
    return render(
        request,
        "classroom/lecturer_hud.html",
        {"session": session, "course": session.course, "site_url": site_url},
    )


@login_required
def lecturer_homework_view(request, hw_id: int):
    hw = get_object_or_404(
        HomeworkAssignment.objects.select_related("course"),
        pk=hw_id,
        course__lecturer=request.user,
    )
    submissions = hw.submissions.all()
    return render(
        request,
        "classroom/lecturer_homework.html",
        {"assignment": hw, "submissions": submissions},
    )


# ---------------------------------------------------------------------------
# Student Web Views
# ---------------------------------------------------------------------------


def _resolve_student_courses_and_name(
    student_id: str,
) -> tuple[str, str, list[Course]]:
    raw_sid = str(student_id or "").strip()
    norm_sid = StudentIdentityValidator.normalize_id_for_lookup(raw_sid)
    candidate_ids = [val for val in dict.fromkeys([raw_sid, norm_sid]) if val]
    if not candidate_ids:
        return ("", "", [])

    roster_entries = list(
        CourseRosterEntry.objects.filter(student_id__in=candidate_ids).select_related(
            "course"
        )
    )
    approved_records = list(
        AttendanceRecord.objects.filter(
            student_id__in=candidate_ids,
            approval_status=AttendanceRecord.ApprovalStatus.APPROVED,
        ).select_related("session__course")
    )
    course_ids = {r.course_id for r in roster_entries} | {
        a.session.course_id for a in approved_records
    }
    resolved_name = ""
    canonical_sid = norm_sid or raw_sid
    if roster_entries:
        resolved_name = roster_entries[0].full_name
        canonical_sid = roster_entries[0].student_id
    elif approved_records:
        resolved_name = approved_records[0].student_name
        canonical_sid = approved_records[0].student_id

    if not course_ids:
        return (canonical_sid, resolved_name, [])

    courses = list(
        Course.objects.filter(id__in=course_ids)
        .select_related("lecturer")
        .prefetch_related("sessions", "assignments")
        .distinct()
    )
    return (canonical_sid, resolved_name, courses)


def _validate_hub_student_id(raw_student_id: str) -> str:
    raw = str(raw_student_id or "").strip()
    if not raw:
        raise ValidationProblemError("Student ID is required.")
    norm = StudentIdentityValidator.normalize_id_for_lookup(raw)
    candidate_ids = [val for val in dict.fromkeys([raw, norm]) if val]
    roster_match = CourseRosterEntry.objects.filter(
        student_id__in=candidate_ids
    ).first()
    if roster_match is not None:
        return roster_match.student_id
    approved_match = AttendanceRecord.objects.filter(
        student_id__in=candidate_ids,
        approval_status=AttendanceRecord.ApprovalStatus.APPROVED,
    ).first()
    if approved_match is not None:
        return approved_match.student_id
    return StudentIdentityValidator.validate_israeli_id(raw)


@never_cache
@require_http_methods(["GET", "POST"])
def student_hub_view(request):
    id_error = ""
    join_error = ""
    entered_student_id = ""
    entered_code = ""
    saved_sid, saved_sname = _get_saved_student_identity(request)

    if request.method == "POST":
        action = request.POST.get("action", "").strip().lower()
        if action == "clear":
            resp = redirect("student_hub")
            _clear_student_cookies(resp)
            return resp
        if "session_code" in request.POST:
            entered_code = request.POST.get("session_code", "").strip().upper()
            if entered_code:
                if LectureSession.objects.filter(session_code=entered_code).exists():
                    return redirect("student_portal", code=entered_code)
                join_error = f"Session code '{entered_code}' was not found. Please check the code shown on the classroom screen."
        else:
            entered_student_id = request.POST.get("student_id", "").strip()
            try:
                canonical_sid = _validate_hub_student_id(entered_student_id)
                resolved_sid, resolved_name, _ = _resolve_student_courses_and_name(
                    canonical_sid
                )
                resp = redirect("student_hub")
                _set_student_cookie(
                    resp, resolved_sid or canonical_sid, resolved_name or saved_sname
                )
                return resp
            except ValidationProblemError as exc:
                id_error = exc.detail
                resp = render(
                    request,
                    "classroom/student_hub.html",
                    {
                        "student_id": "",
                        "student_name": "",
                        "entered_student_id": entered_student_id,
                        "entered_code": entered_code,
                        "id_error": id_error,
                        "join_error": join_error,
                        "course_cards": [],
                    },
                )
                _clear_student_cookies(resp)
                return resp

    resolved_sid = ""
    resolved_name = ""
    course_cards = []
    if saved_sid:
        resolved_sid, lookup_name, courses = _resolve_student_courses_and_name(saved_sid)
        resolved_name = lookup_name or saved_sname
        for course in courses:
            sessions = list(course.sessions.all())
            live_sessions = [s for s in sessions if s.is_active()]
            assignments = list(course.assignments.all())
            course_cards.append(
                {
                    "course": course,
                    "lessons_count": len(sessions),
                    "live_count": len(live_sessions),
                    "live_sessions": live_sessions,
                    "summaries_count": sum(
                        1
                        for s in sessions
                        if s.summary_status == LectureSession.SummaryStatus.PUBLISHED
                        and bool(s.video_summary_published)
                    ),
                    "homework_count": len(assignments),
                }
            )

    resp = render(
        request,
        "classroom/student_hub.html",
        {
            "student_id": resolved_sid or saved_sid,
            "student_name": resolved_name,
            "entered_student_id": entered_student_id,
            "entered_code": entered_code,
            "id_error": id_error,
            "join_error": join_error,
            "course_cards": course_cards,
        },
    )
    if saved_sid and resolved_name and resolved_name != saved_sname:
        _set_student_cookie(resp, resolved_sid or saved_sid, resolved_name)
    return resp


@never_cache
@require_http_methods(["GET", "POST"])
def student_course_detail_view(request, course_id: int):
    course = get_object_or_404(
        Course.objects.select_related("lecturer"), pk=course_id
    )
    gate_error = ""
    access_status = "UNIDENTIFIED"
    entered_student_id = ""
    saved_sid, saved_sname = _get_saved_student_identity(request)

    if request.method == "POST":
        if request.POST.get("action", "").strip().lower() == "clear":
            resp = redirect("student_hub")
            _clear_student_cookies(resp)
            return resp
        entered_student_id = request.POST.get("student_id", "").strip()
        try:
            normalized_id = _validate_hub_student_id(entered_student_id)
            allowed, access_status, access_message = _student_course_access_details(
                course, normalized_id
            )
            if allowed:
                canonical_sid, resolved_name, _ = _resolve_student_courses_and_name(
                    normalized_id
                )
                resp = redirect("student_course_detail", course_id=course.id)
                _set_student_cookie(
                    resp, canonical_sid or normalized_id, resolved_name or saved_sname
                )
                return resp
            gate_error = access_message
        except ValidationProblemError as exc:
            gate_error = exc.detail
            access_status = "INVALID_ID"
        resp = render(
            request,
            "classroom/student_course_detail.html",
            {
                "course": course,
                "has_access": False,
                "gate_error": gate_error,
                "access_status": access_status,
                "entered_student_id": entered_student_id,
                "student_id": "",
                "student_name": "",
                "lesson_items": [],
                "homework_items": [],
            },
        )
        _clear_student_cookies(resp)
        return resp

    sid = _get_student_id_from_request(request)
    has_access, access_status, gate_message = _student_course_access_details(course, sid)
    if not has_access:
        if sid:
            gate_error = gate_message
            entered_student_id = sid
        return render(
            request,
            "classroom/student_course_detail.html",
            {
                "course": course,
                "has_access": False,
                "gate_error": gate_error,
                "access_status": access_status,
                "entered_student_id": entered_student_id,
                "student_id": "",
                "student_name": "",
                "lesson_items": [],
                "homework_items": [],
            },
        )

    canonical_sid, lookup_name, _ = _resolve_student_courses_and_name(sid)
    student_name = lookup_name or saved_sname
    cand_ids = [
        val
        for val in dict.fromkeys(
            [sid, canonical_sid, StudentIdentityValidator.normalize_id_for_lookup(sid)]
        )
        if val
    ]
    att_by_session = {
        rec.session_id: rec
        for rec in AttendanceRecord.objects.filter(
            session__course=course, student_id__in=cand_ids
        )
    }
    sub_by_hw = {
        sub.assignment_id: sub
        for sub in HomeworkSubmission.objects.filter(
            assignment__course=course, student_id__in=cand_ids
        )
    }

    lesson_items = []
    for sess in course.sessions.all():
        sess_allowed, _, _ = _student_session_access_details(sess, canonical_sid or sid)
        lesson_items.append(
            {
                "session": sess,
                "is_live": sess.is_active(),
                "has_published_summary": (
                    sess.summary_status == LectureSession.SummaryStatus.PUBLISHED
                    and bool(sess.video_summary_published)
                ),
                "attendance_record": att_by_session.get(sess.id),
                "session_access_allowed": sess_allowed,
                "qa_count": sess.comments.filter(is_hidden=False).count(),
            }
        )

    homework_items = []
    for hw in course.assignments.all():
        sub = sub_by_hw.get(hw.id)
        homework_items.append(
            {
                "assignment": hw,
                "submission": sub,
                "show_grade": bool(
                    sub and hw.results_published and sub.score is not None
                ),
            }
        )

    resp = render(
        request,
        "classroom/student_course_detail.html",
        {
            "course": course,
            "has_access": True,
            "gate_error": "",
            "access_status": access_status,
            "entered_student_id": "",
            "student_id": canonical_sid or sid,
            "student_name": student_name,
            "lesson_items": lesson_items,
            "homework_items": homework_items,
        },
    )
    if sid and student_name and student_name != saved_sname:
        _set_student_cookie(resp, canonical_sid or sid, student_name)
    return resp


@never_cache
def student_portal_view(request, code: str):
    session = get_object_or_404(
        LectureSession.objects.select_related("course"),
        session_code=code.strip().upper(),
    )
    token = request.GET.get("t", "").strip()
    saved_sid, saved_sname = _get_saved_student_identity(request)
    is_first_time_login = not bool(saved_sid and saved_sname)
    resp = render(
        request,
        "classroom/student_portal.html",
        {
            "session": session,
            "course": session.course,
            "prefill_token": token,
            "saved_student_id": saved_sid,
            "saved_student_name": saved_sname,
            "is_first_time_login": is_first_time_login,
        },
    )
    if token and is_first_time_login:
        resp.set_signed_cookie(
            STUDENT_FIRST_QR_COOKIE,
            f"{session.session_code}:{token}",
            httponly=True,
            samesite="Lax",
            max_age=120,
        )
    return resp


@never_cache
@require_http_methods(["GET", "POST"])
def student_homework_view(request, hw_id: int):
    hw = get_object_or_404(
        HomeworkAssignment.objects.select_related("course"),
        pk=hw_id,
    )
    is_lecturer_preview = (
        request.GET.get("preview", "").strip().lower() == "lecturer"
        and _is_course_lecturer(request, hw.course)
    )
    gate_error = ""
    access_status = "UNIDENTIFIED"
    entered_student_id = ""

    if request.method == "POST":
        entered_student_id = request.POST.get("student_id", "").strip()
        try:
            normalized_id = StudentIdentityValidator.validate_israeli_id(
                entered_student_id
            )
            allowed, access_status, access_message = _student_course_access_details(
                hw.course, normalized_id
            )
            if is_lecturer_preview or allowed:
                canonical_sid, resolved_name, _ = _resolve_student_courses_and_name(
                    normalized_id
                )
                resp = redirect("student_homework", hw_id=hw.id)
                _set_student_cookie(
                    resp, canonical_sid or normalized_id, resolved_name
                )
                return resp
            gate_error = access_message
        except ValidationProblemError as exc:
            gate_error = exc.detail
            access_status = "INVALID_ID"
        resp = render(
            request,
            "classroom/student_homework.html",
            {
                "assignment": hw,
                "course": hw.course,
                "has_access": False,
                "gate_error": gate_error,
                "access_status": access_status,
                "entered_student_id": entered_student_id,
                "is_lecturer_preview": False,
            },
        )
        _clear_student_cookies(resp)
        return resp

    sid = _get_student_id_from_request(request)
    saved_sid, saved_sname = _get_saved_student_identity(request)
    verified_sid = ""
    verified_name = ""
    existing_sub = None
    if is_lecturer_preview:
        has_access = True
        access_status = "LECTURER"
    else:
        has_access, access_status, gate_message = _student_course_access_details(
            hw.course, sid
        )
        if sid and not has_access:
            gate_error = gate_message
            entered_student_id = sid
        elif has_access and sid:
            canonical_sid, lookup_name, _ = _resolve_student_courses_and_name(sid)
            verified_sid = canonical_sid or sid
            verified_name = lookup_name or saved_sname
            cand_ids = [
                val
                for val in dict.fromkeys(
                    [
                        sid,
                        verified_sid,
                        StudentIdentityValidator.normalize_id_for_lookup(sid),
                    ]
                )
                if val
            ]
            if cand_ids:
                existing_sub = HomeworkSubmission.objects.filter(
                    assignment=hw, student_id__in=cand_ids
                ).first()

    return render(
        request,
        "classroom/student_homework.html",
        {
            "assignment": hw,
            "course": hw.course,
            "has_access": has_access,
            "gate_error": gate_error,
            "access_status": access_status,
            "entered_student_id": entered_student_id,
            "is_lecturer_preview": is_lecturer_preview,
            "verified_student_id": verified_sid,
            "verified_student_name": verified_name,
            "existing_submission": existing_sub,
        },
    )


# ---------------------------------------------------------------------------
# REST API v1 Endpoints
# ---------------------------------------------------------------------------


def _get_owned_course_or_404(request, course_id: int) -> Course:
    course = Course.objects.filter(pk=course_id).first()
    if course is None:
        raise NotFoundProblemError(f"Course {course_id} not found.")
    _require_course_lecturer(request, course)
    return course


@csrf_exempt
@require_POST
def api_import_roster(request, course_id: int):
    try:
        course = _get_owned_course_or_404(request, course_id)
        uploaded = request.FILES.get("file")
        result = RosterService.import_roster_file(course, uploaded)
        return JsonResponse(result, status=200)
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@csrf_exempt
@require_http_methods(["GET", "POST"])
def api_course_roster(request, course_id: int):
    try:
        course = _get_owned_course_or_404(request, course_id)
        if request.method == "GET":
            entries = RosterService.list_entries(course, request.GET.get("q", ""))
            return JsonResponse(
                {
                    "entries": [RosterService.serialize_entry(e) for e in entries],
                    "total": course.roster_count(),
                },
                status=200,
            )
        body = _json_body(request)
        entry = RosterService.add_manual_entry(
            course=course,
            student_id=body.get("student_id", ""),
            full_name=body.get("full_name", ""),
            email=body.get("email", ""),
        )
        return JsonResponse(
            {
                "entry": RosterService.serialize_entry(entry),
                "total": course.roster_count(),
            },
            status=201,
        )
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@csrf_exempt
@require_http_methods(["PATCH", "DELETE"])
def api_course_roster_entry(request, course_id: int, entry_id: int):
    try:
        course = _get_owned_course_or_404(request, course_id)
        entry = CourseRosterEntry.objects.filter(pk=entry_id, course=course).first()
        if entry is None:
            raise NotFoundProblemError(
                f"Roster entry {entry_id} was not found on this course."
            )
        if request.method == "DELETE":
            RosterService.delete_entry(entry)
            return JsonResponse(
                {"deleted": True, "total": course.roster_count()}, status=200
            )
        body = _json_body(request)
        updated = RosterService.update_entry(
            entry=entry,
            student_id=body.get("student_id", entry.student_id),
            full_name=body.get("full_name", entry.full_name),
            email=body.get("email", entry.email),
        )
        return JsonResponse(
            {
                "entry": RosterService.serialize_entry(updated),
                "total": course.roster_count(),
            },
            status=200,
        )
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@csrf_exempt
@require_POST
def api_clear_roster(request, course_id: int):
    try:
        course = _get_owned_course_or_404(request, course_id)
        deleted_count = RosterService.clear_roster(course)
        return JsonResponse({"deleted_count": deleted_count, "total": 0}, status=200)
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@never_cache
@require_GET
def api_live_state(request, code: str):
    try:
        session = _get_session_or_404(code)
        portal_mode = request.GET.get("portal", "").strip().lower()
        is_lecturer = (
            portal_mode != "student"
            and "student_id" not in request.GET
            and _is_course_lecturer(request, session.course)
        )
        student_id = StudentIdentityValidator.normalize_id_for_lookup(
            _get_student_id_from_request(request)
        )
        search_q = request.GET.get("q", "")
        status_filter = request.GET.get("filter", "all")

        access_allowed, access_status, access_message = _student_session_access_details(
            session, student_id
        )
        can_view_content = is_lecturer or access_allowed
        student_att = (
            AttendanceRecord.objects.filter(
                session=session, student_id=student_id
            ).first()
            if (student_id and not is_lecturer)
            else None
        )
        is_checked_in = bool(
            student_att is not None
            and student_att.status
            in (AttendanceRecord.Status.PRESENT, AttendanceRecord.Status.LATE)
            and student_att.approval_status != AttendanceRecord.ApprovalStatus.REJECTED
        )

        payload = {
            "session_code": session.session_code,
            "title": session.title,
            "course_code": session.course.code,
            "course_title": session.course.title,
            "status": session.status,
            "qa_mode": "LIVE" if session.is_active() else "OFFLINE",
            "seconds_remaining": AttendanceTokenService.seconds_remaining(),
            "student_access": {
                "allowed": bool(can_view_content),
                "status": "LECTURER" if is_lecturer else access_status,
                "student_id": student_id,
                "message": "Lecturer view." if is_lecturer else access_message,
            },
            "student_checkin": {
                "checked_in": is_checked_in,
                "status": student_att.status if student_att else None,
                "approval_status": student_att.approval_status if student_att else None,
            },
            "active_poll": None,
            "poll_history": [],
            "comments": [],
            "summary_status": (
                session.summary_status
                if can_view_content
                else LectureSession.SummaryStatus.NONE
            ),
            "published_summary": None,
            "assignments": [],
        }

        if can_view_content:
            active_poll = session.polls.filter(is_active=True).first()
            payload["active_poll"] = (
                ClassroomInteractionService.serialize_poll(
                    active_poll,
                    viewer_is_lecturer=is_lecturer,
                    student_id=student_id,
                )
                if active_poll
                else None
            )
            payload["poll_history"] = [
                ClassroomInteractionService.serialize_poll(
                    p, viewer_is_lecturer=is_lecturer, student_id=student_id
                )
                for p in session.polls.filter(
                    is_active=False, closed_at__isnull=False
                )[:10]
            ]
            payload["comments"] = ClassroomInteractionService.serialize_comments(
                session, viewer_is_lecturer=is_lecturer, student_id=student_id
            )
            payload["published_summary"] = (
                session.video_summary_published
                if session.summary_status == LectureSession.SummaryStatus.PUBLISHED
                else None
            )
            payload["assignments"] = [
                {
                    "id": hw.id,
                    "title": hw.title,
                    "prompt": hw.prompt,
                    "has_attachment": hw.has_attachment,
                    "attachment_name": hw.attachment_name,
                    "attachment_size_display": hw.attachment_size_display,
                    "is_pdf_attachment": hw.is_pdf_attachment,
                    "is_slide_attachment": hw.is_slide_attachment,
                }
                for hw in session.course.assignments.all()
            ]

        if is_lecturer:
            base_url = request.build_absolute_uri("/").rstrip("/")
            token, pin = AttendanceTokenService.generate_token_and_pin(session)
            payload["checked_in_count"] = session.checked_in_count()
            payload["enrolled_count"] = session.course.roster_count()
            payload["pending_count"] = session.attendance_records.filter(
                approval_status=AttendanceRecord.ApprovalStatus.PENDING
            ).count()
            payload["photo_headcount"] = session.effective_headcount()
            payload["photo_headcount_raw"] = session.photo_headcount
            payload["photo_headcount_adjusted"] = session.photo_headcount_adjusted
            payload["qr_vs_photo_gap"] = session.qr_vs_photo_gap()
            payload["qr_svg"] = AttendanceTokenService.build_qr_svg(session, base_url)
            payload["pin"] = pin
            payload["qr_token"] = token
            payload["attendance_rows"] = _build_attendance_rows_json(
                session, search_q=search_q, status_filter=status_filter
            )
            payload["prepared_polls"] = [
                ClassroomInteractionService.serialize_poll(
                    p, viewer_is_lecturer=True
                )
                for p in session.polls.filter(
                    is_active=False, closed_at__isnull=True
                ).order_by("created_at")
            ]
            payload["draft_summary"] = session.video_summary_draft
            payload["teaching_review"] = session.teaching_review
        return JsonResponse(payload, status=200)
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@never_cache
@csrf_exempt
@require_POST
def api_identify_student(request, code: str):
    try:
        session = _get_session_or_404(code)
        data = _json_body(request)
        raw_sid = str(data.get("student_id", "")).strip()
        has_name_field = "student_name" in data
        raw_name = str(data.get("student_name", "")).strip() if has_name_field else ""

        if not raw_sid and not raw_name:
            student_id = ""
            student_name = None
        else:
            student_id = StudentIdentityValidator.validate_israeli_id(raw_sid)
            student_name = (
                StudentIdentityValidator.validate_full_name(raw_name)
                if has_name_field
                else None
            )

        allowed, access_status, message = _student_session_access_details(
            session, student_id
        )
        resp = JsonResponse(
            {
                "student_id": student_id,
                "student_name": student_name or "",
                "allowed": allowed,
                "status": access_status,
                "message": message,
            },
            status=200,
        )
        if student_id:
            _set_student_cookie(resp, student_id, student_name=student_name)
        else:
            _clear_student_cookies(resp)
        return resp
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@csrf_exempt
@require_POST
def api_checkin(request, code: str):
    try:
        session = _get_session_or_404(code)
        data = _json_body(request)
        student_id = data.get("student_id", "")
        student_name = data.get("student_name", "")
        candidate = data.get("token") or data.get("pin") or ""

        existing_cookie = request.get_signed_cookie(
            AttendanceRegistrationService.DEVICE_COOKIE_NAME, default=""
        )
        raw_cookie = existing_cookie or secrets.token_urlsafe(24)

        saved_sid, saved_sname = _get_saved_student_identity(request)
        try:
            first_qr_cookie = str(
                request.get_signed_cookie(STUDENT_FIRST_QR_COOKIE, default="")
            ).strip()
        except BadSignature:
            first_qr_cookie = ""
        cleaned_candidate = str(candidate or "").strip()
        extra_qr_grace = (
            bool(data.get("first_time_login"))
            or (not (saved_sid and saved_sname))
            or (
                bool(cleaned_candidate)
                and first_qr_cookie == f"{session.session_code}:{cleaned_candidate}"
            )
        )

        record = AttendanceRegistrationService.register_check_in(
            session=session,
            student_id=student_id,
            student_name=student_name,
            candidate_token=candidate,
            device_cookie_id=raw_cookie,
            extra_qr_grace=extra_qr_grace,
        )
        resp = JsonResponse(
            {
                "id": record.id,
                "student_id": record.student_id,
                "student_name": record.student_name,
                "status": record.status,
                "approval_status": record.approval_status,
                "not_on_roster": record.not_on_roster,
                "check_in_method": record.check_in_method,
                "checked_in_at": record.checked_in_at.isoformat(),
                "access_allowed": (
                    record.approval_status == AttendanceRecord.ApprovalStatus.APPROVED
                ),
            },
            status=201,
        )
        if not existing_cookie:
            resp.set_signed_cookie(
                AttendanceRegistrationService.DEVICE_COOKIE_NAME,
                raw_cookie,
                httponly=True,
                samesite="Lax",
                max_age=86400 * 7,
            )
        if record.approval_status != AttendanceRecord.ApprovalStatus.REJECTED:
            _set_student_cookie(
                resp, record.student_id, student_name=record.student_name
            )
        if STUDENT_FIRST_QR_COOKIE in request.COOKIES:
            resp.delete_cookie(STUDENT_FIRST_QR_COOKIE)
        return resp
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@csrf_exempt
@require_POST
def api_photo_headcount(request, code: str):
    try:
        session = _get_session_or_404(code)
        _require_course_lecturer(request, session.course)
        if "photo" in request.FILES:
            raw_bytes = request.FILES["photo"].read()
            result = PhotoHeadcountService.count_students_from_bytes(
                session, raw_bytes
            )
            return JsonResponse(result, status=200)

        data = _json_body(request)
        if "adjusted_count" in data:
            PhotoHeadcountService.adjust_headcount(
                session, data["adjusted_count"]
            )
            return JsonResponse(
                {
                    "detected_count": session.photo_headcount,
                    "effective_headcount": session.effective_headcount(),
                    "qr_count": session.checked_in_count(),
                    "gap": session.qr_vs_photo_gap(),
                },
                status=200,
            )
        raise ValidationProblemError(
            "Provide a 'photo' image file upload or 'adjusted_count' integer."
        )
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@csrf_exempt
@require_http_methods(["PATCH", "POST"])
def api_moderate_attendance(request, record_id: int):
    try:
        record = (
            AttendanceRecord.objects.select_related("session", "session__course")
            .filter(pk=record_id)
            .first()
        )
        if record is None:
            raise NotFoundProblemError(f"AttendanceRecord {record_id} not found.")
        _require_course_lecturer(request, record.session.course)
        data = _json_body(request)
        action = str(data.get("action", "")).strip().lower()

        if action in ("approve", "reject"):
            add_to_roster = bool(data.get("add_to_roster", False))
            record = AttendanceRegistrationService.moderate_pending(
                record,
                approve=(action == "approve"),
                add_to_roster=add_to_roster,
            )
            if record is None:
                return JsonResponse(
                    {
                        "id": record_id,
                        "deleted": True,
                        "approval_status": "DELETED",
                    },
                    status=200,
                )
        elif action == "set_status" or "status" in data:
            record = AttendanceRegistrationService.set_manual_status(
                session=record.session,
                student_id=record.student_id,
                student_name=record.student_name,
                status=data.get("status", ""),
            )
        else:
            raise ValidationProblemError(
                "Specify action ('approve', 'reject', 'set_status') or 'status'."
            )

        return JsonResponse(
            {
                "id": record.id,
                "student_id": record.student_id,
                "status": record.status,
                "approval_status": record.approval_status,
                "not_on_roster": record.not_on_roster,
            },
            status=200,
        )
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@csrf_exempt
@require_POST
def api_manual_attendance(request, code: str):
    try:
        session = _get_session_or_404(code)
        _require_course_lecturer(request, session.course)
        data = _json_body(request)
        record = AttendanceRegistrationService.set_manual_status(
            session=session,
            student_id=data.get("student_id", ""),
            student_name=data.get("student_name", ""),
            status=data.get("status", ""),
        )
        return JsonResponse(
            {
                "id": record.id,
                "student_id": record.student_id,
                "student_name": record.student_name,
                "status": record.status,
                "approval_status": record.approval_status,
            },
            status=200,
        )
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@require_GET
def api_export_session(request, code: str, fmt: str):
    try:
        session = _get_session_or_404(code)
        _require_course_lecturer(request, session.course)
        fmt_low = fmt.lower()
        if fmt_low == "csv":
            data = SpreadsheetExportService.export_session_csv(session)
            resp = HttpResponse(data, content_type="text/csv; charset=utf-8")
            resp["Content-Disposition"] = (
                f'attachment; filename="attendance_{session.session_code}.csv"'
            )
            return resp
        if fmt_low == "xlsx":
            data = SpreadsheetExportService.export_session_xlsx(session)
            resp = HttpResponse(
                data,
                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
            resp["Content-Disposition"] = (
                f'attachment; filename="attendance_{session.session_code}.xlsx"'
            )
            return resp
        raise ValidationProblemError("Supported export formats are 'csv' and 'xlsx'.")
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@require_GET
def api_export_course_matrix(request, course_id: int, fmt: str):
    try:
        course = Course.objects.filter(pk=course_id).first()
        if course is None:
            raise NotFoundProblemError(f"Course {course_id} not found.")
        _require_course_lecturer(request, course)
        fmt_low = fmt.lower()
        if fmt_low == "csv":
            data = SpreadsheetExportService.export_course_matrix_csv(course)
            resp = HttpResponse(data, content_type="text/csv; charset=utf-8")
            resp["Content-Disposition"] = (
                f'attachment; filename="course_matrix_{course.code}.csv"'
            )
            return resp
        if fmt_low == "xlsx":
            data = SpreadsheetExportService.export_course_matrix_xlsx(course)
            resp = HttpResponse(
                data,
                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
            resp["Content-Disposition"] = (
                f'attachment; filename="course_matrix_{course.code}.xlsx"'
            )
            return resp
        raise ValidationProblemError("Supported export formats are 'csv' and 'xlsx'.")
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@csrf_exempt
@require_POST
def api_post_comment(request, code: str):
    try:
        session = _get_session_or_404(code)
        data = _json_body(request)
        student_id = _get_student_id_from_request(request, data)
        _require_session_student_access(request, session, student_id)
        comment = ClassroomInteractionService.post_comment(
            session=session,
            student_id=student_id,
            student_name=data.get("student_name", ""),
            category=data.get("category", Comment.Category.QUESTION),
            body=data.get("body", ""),
            is_anonymous_to_peers=bool(data.get("is_anonymous_to_peers", False)),
        )
        is_lecturer = (
            str(data.get("portal", "")).strip().lower() != "student"
            and _is_course_lecturer(request, session.course)
        )
        return JsonResponse(
            {
                "id": comment.id,
                "category": comment.category,
                "body": comment.body,
                "author_display": comment.visible_author(for_lecturer=is_lecturer),
                "session_mode": "LIVE" if comment.submitted_during_live else "OFFLINE",
                "upvotes": comment.upvotes,
            },
            status=201,
        )
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@csrf_exempt
@require_POST
def api_post_reply(request, comment_id: int):
    try:
        comment = (
            Comment.objects.select_related("session", "session__course")
            .filter(pk=comment_id)
            .first()
        )
        if comment is None:
            raise NotFoundProblemError(f"Comment {comment_id} not found.")
        data = _json_body(request)
        portal_mode = str(data.get("portal", "")).strip().lower()
        explicit_student_reply = (
            portal_mode == "student"
            or "author_id" in data
            or "student_id" in data
        )
        is_lecturer = (
            not explicit_student_reply
            and _is_course_lecturer(request, comment.session.course)
        )
        role = "LECTURER" if is_lecturer else "STUDENT"
        if is_lecturer:
            author_id = str(request.user.id)
        else:
            author_id = (
                str(data.get("author_id", "")).strip()
                or _get_student_id_from_request(request, data)
            )
            _require_session_student_access(request, comment.session, author_id)
        author_name = (
            (request.user.get_full_name() or request.user.username)
            if is_lecturer
            else data.get("author_name", "")
        )
        reply = ClassroomInteractionService.post_reply(
            comment=comment,
            author_role=role,
            author_id=author_id,
            author_name=author_name,
            body=data.get("body", ""),
            is_anonymous_to_peers=bool(data.get("is_anonymous_to_peers", False)),
        )
        return JsonResponse(
            {
                "id": reply.id,
                "comment_id": comment.id,
                "author_role": reply.author_role,
                "author_display": reply.visible_author(for_lecturer=is_lecturer),
                "body": reply.body,
            },
            status=201,
        )
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@csrf_exempt
@require_POST
def api_upvote_comment(request, comment_id: int):
    try:
        comment = (
            Comment.objects.select_related("session", "session__course")
            .filter(pk=comment_id)
            .first()
        )
        if comment is None:
            raise NotFoundProblemError(f"Comment {comment_id} not found.")
        data = _json_body(request)
        sid = _get_student_id_from_request(request, data)
        _require_session_student_access(request, comment.session, sid)
        upvotes = ClassroomInteractionService.upvote_comment(comment_id, sid)
        return JsonResponse(
            {"id": comment_id, "upvotes": upvotes, "has_upvoted": True},
            status=200,
        )
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@csrf_exempt
@require_http_methods(["PATCH", "POST", "DELETE"])
def api_moderate_comment(request, comment_id: int):
    try:
        comment = (
            Comment.objects.select_related("session", "session__course")
            .filter(pk=comment_id)
            .first()
        )
        if comment is None:
            raise NotFoundProblemError(f"Comment {comment_id} not found.")
        _require_course_lecturer(request, comment.session.course)
        data = _json_body(request)
        action = (
            "delete"
            if request.method == "DELETE"
            else data.get("action", "")
        )
        updated = ClassroomInteractionService.moderate_comment(comment, action)
        if updated is None:
            return JsonResponse({"id": comment_id, "deleted": True}, status=200)
        return JsonResponse(
            {
                "id": updated.id,
                "is_resolved": updated.is_resolved,
                "is_pinned": updated.is_pinned,
                "is_hidden": updated.is_hidden,
            },
            status=200,
        )
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@csrf_exempt
@require_POST
def api_launch_poll(request, code: str):
    try:
        session = _get_session_or_404(code)
        _require_course_lecturer(request, session.course)
        data = _json_body(request)
        raw_options = data.get("options")
        if isinstance(raw_options, str):
            raw_options = [line.strip() for line in raw_options.splitlines() if line.strip()]
        poll = ClassroomInteractionService.launch_poll(
            session=session,
            preset_type=data.get("preset_type", Poll.PresetType.CUSTOM),
            question=data.get("question", ""),
            options=raw_options,
            launch_now=bool(data.get("launch_now", True)),
        )
        return JsonResponse(
            ClassroomInteractionService.serialize_poll(poll, viewer_is_lecturer=True),
            status=201,
        )
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@csrf_exempt
@require_POST
def api_vote_poll(request, poll_id: int):
    try:
        poll = (
            Poll.objects.select_related("session", "session__course")
            .filter(pk=poll_id)
            .first()
        )
        if poll is None:
            raise NotFoundProblemError(f"Poll {poll_id} not found.")
        data = _json_body(request)
        sid = _get_student_id_from_request(request, data)
        _require_session_student_access(request, poll.session, sid)
        result = ClassroomInteractionService.cast_vote(
            poll=poll,
            option_id=data.get("option_id"),
            student_id=sid,
        )
        return JsonResponse(result, status=201)
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@csrf_exempt
@require_POST
def api_close_poll(request, poll_id: int):
    try:
        poll = Poll.objects.select_related("session", "session__course").filter(
            pk=poll_id
        ).first()
        if poll is None:
            raise NotFoundProblemError(f"Poll {poll_id} not found.")
        _require_course_lecturer(request, poll.session.course)
        ClassroomInteractionService.close_poll(poll)
        return JsonResponse(
            ClassroomInteractionService.serialize_poll(poll, viewer_is_lecturer=True),
            status=200,
        )
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@csrf_exempt
@require_POST
def api_activate_poll(request, poll_id: int):
    try:
        poll = Poll.objects.select_related("session", "session__course").filter(
            pk=poll_id
        ).first()
        if poll is None:
            raise NotFoundProblemError(f"Poll {poll_id} not found.")
        _require_course_lecturer(request, poll.session.course)
        ClassroomInteractionService.activate_poll(poll)
        return JsonResponse(
            ClassroomInteractionService.serialize_poll(poll, viewer_is_lecturer=True),
            status=200,
        )
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@csrf_exempt
@require_http_methods(["DELETE", "POST"])
def api_delete_poll(request, poll_id: int):
    try:
        poll = Poll.objects.select_related("session", "session__course").filter(
            pk=poll_id
        ).first()
        if poll is None:
            raise NotFoundProblemError(f"Poll {poll_id} not found.")
        _require_course_lecturer(request, poll.session.course)
        ClassroomInteractionService.delete_poll(poll)
        return JsonResponse({"deleted": True, "id": poll_id}, status=200)
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@csrf_exempt
@require_POST
def api_generate_summary_draft(request, code: str):
    try:
        session = _get_session_or_404(code)
        _require_course_lecturer(request, session.course)
        if request.FILES.get("file"):
            transcript_text = request.POST.get("transcript", "")
            language = request.POST.get("language", "en")
            uploaded_file = request.FILES["file"]
        else:
            data = _json_body(request)
            transcript_text = data.get("transcript", "")
            language = data.get("language", "en")
            uploaded_file = None

        draft = GeminiAIService.generate_session_summary_draft(
            session=session,
            transcript_text=transcript_text,
            uploaded_file=uploaded_file,
            language=language,
        )
        return JsonResponse(
            {
                "summary_status": session.summary_status,
                "video_summary_draft": draft,
                "teaching_review": session.teaching_review,
            },
            status=200,
        )
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@csrf_exempt
@require_POST
def api_publish_summary(request, code: str):
    try:
        session = _get_session_or_404(code)
        _require_course_lecturer(request, session.course)
        data = _json_body(request)
        edited = data.get("video_summary_draft")
        updated = GeminiAIService.publish_session_summary(
            session=session, edited_draft=edited
        )
        return JsonResponse(
            {
                "summary_status": updated.summary_status,
                "video_summary_published": updated.video_summary_published,
            },
            status=200,
        )
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@csrf_exempt
@require_POST
def api_delete_summary(request, code: str):
    try:
        session = _get_session_or_404(code)
        _require_course_lecturer(request, session.course)
        updated = GeminiAIService.delete_session_summary(session)
        return JsonResponse(
            {
                "deleted": True,
                "summary_status": updated.summary_status,
                "video_summary_draft": None,
                "video_summary_published": None,
                "teaching_review": None,
            },
            status=200,
        )
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@csrf_exempt
@require_POST
def api_submit_homework(request, hw_id: int):
    try:
        assignment = (
            HomeworkAssignment.objects.select_related("course")
            .filter(pk=hw_id)
            .first()
        )
        if assignment is None:
            raise NotFoundProblemError(f"HomeworkAssignment {hw_id} not found.")
        if request.FILES.get("file"):
            sid = _get_student_id_from_request(request)
            name = request.POST.get("student_name", "").strip()
            github_url = request.POST.get("github_url", "").strip()
            code_content = request.FILES["file"].read().decode(
                "utf-8-sig", errors="replace"
            )
        else:
            data = _json_body(request)
            sid = _get_student_id_from_request(request, data)
            name = str(data.get("student_name", "")).strip()
            github_url = str(data.get("github_url", "")).strip()
            code_content = str(data.get("code_content", "")).strip()

        sid = StudentIdentityValidator.normalize_id_for_lookup(sid)
        _require_course_student_access(request, assignment.course, sid)
        if assignment.is_past_due:
            raise ValidationProblemError(
                "The submission deadline for this assignment has passed."
            )
        sid, name = StudentIdentityValidator.validate_id_and_name(sid, name)
        if not github_url and not code_content:
            raise ValidationProblemError(
                "Provide either a public GitHub repository URL or code/file content."
            )

        if github_url:
            from classroom.services.github_repo import GitHubRepoService

            GitHubRepoService.parse_owner_repo(github_url)
            sub_type = HomeworkSubmission.SubmissionType.GITHUB_URL
        else:
            sub_type = HomeworkSubmission.SubmissionType.FILE_OR_TEXT

        sub, _ = HomeworkSubmission.objects.update_or_create(
            assignment=assignment,
            student_id=sid,
            defaults={
                "student_name": name,
                "submission_type": sub_type,
                "github_url": github_url,
                "code_content": code_content,
                "submitted_at": timezone.now(),
            },
        )
        resp = JsonResponse(
            {
                "id": sub.id,
                "student_id": sub.student_id,
                "student_name": sub.student_name,
                "submission_type": sub.submission_type,
                "github_url": sub.github_url,
            },
            status=201,
        )
        if not _is_course_lecturer(request, assignment.course):
            _set_student_cookie(resp, sid, student_name=name)
        return resp
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@csrf_exempt
@require_POST
def api_analyze_homework(request, hw_id: int):
    try:
        assignment = HomeworkAssignment.objects.select_related("course").filter(
            pk=hw_id
        ).first()
        if assignment is None:
            raise NotFoundProblemError(f"HomeworkAssignment {hw_id} not found.")
        _require_course_lecturer(request, assignment.course)
        data = {}
        if request.body:
            try:
                data = _json_body(request)
            except Exception:
                data = {}
        language = data.get("language", "en")
        updated = GeminiAIService.run_batch_homework_review(
            assignment, language=language
        )
        submissions = [
            {
                "id": s.id,
                "student_id": s.student_id,
                "student_name": s.student_name,
                "submission_type": s.submission_type,
                "github_url": s.github_url,
                "score": s.score,
                "qualitative_feedback": s.qualitative_feedback,
                "anonymized_peer_insight": s.anonymized_peer_insight,
                "fetch_error": s.fetch_error,
            }
            for s in updated.submissions.order_by("student_id")
        ]
        return JsonResponse(
            {
                "analysis_status": updated.analysis_status,
                "cohort_summary": updated.cohort_summary,
                "submissions": submissions,
            },
            status=200,
        )
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


def _extract_student_identity_from_submission(
    filename: str, content: str, roster_map: dict[str, str]
) -> tuple[str, str, str]:
    """Extract (student_id, student_name, warning) from filename/content or roster.

    Handles ID-only, name-only, and neither-found cases without dismissing the file.
    """
    import pathlib
    import re as _re

    combined = f"{filename}\n{content[:2000]}"
    id_match = _re.search(
        r"(?:student[_\s-]*id|id|ת\.?ז\.?)[\s:#-]*([0-9]{5,12})",
        combined,
        flags=_re.IGNORECASE,
    )
    if not id_match:
        id_match = _re.search(r"\b([0-9]{7,10})\b", combined)
    student_id = id_match.group(1) if id_match else ""

    name_match = _re.search(
        r"(?im)^[ \t]*(?:#|//)?[ \t]*(?:student[_\s-]*name|full[_\s-]*name|name|שם)[ \t]*[:=-][ \t]*([^\r\n|,;]{2,80})",
        content[:2000],
    )
    student_name = name_match.group(1).strip() if name_match else ""

    matched_roster = False
    if student_id and student_id in roster_map:
        student_name = student_name or roster_map[student_id]
        matched_roster = True
    if not student_id and student_name:
        for rid, rname in roster_map.items():
            if rname.lower() == student_name.lower():
                student_id = rid
                matched_roster = True
                break
    if not student_id:
        for rid, rname in roster_map.items():
            if rname and rname.lower() in combined.lower():
                student_id = rid
                student_name = student_name or rname
                matched_roster = True
                break

    warning = ""
    stem = pathlib.Path(filename).stem
    safe = _re.sub(r"[^A-Za-z0-9_-]", "", stem)[:24] or "unknown"
    if not student_id and student_name:
        name_slug = _re.sub(r"[^A-Za-z0-9_-]", "", student_name.replace(" ", "_"))[:24] or safe
        student_id = f"NAME_{name_slug}"
        warning = "UNMATCHED: Only name found; no matching student in app roster."
    elif student_id and not matched_roster and roster_map:
        if not student_name:
            student_name = stem.replace("_", " ").strip()[:80]
        warning = "UNMATCHED: No matching student found in app roster."
    elif not student_id and not student_name:
        student_id = f"UNMATCHED_{safe}"
        student_name = stem.replace("_", " ").strip()[:80]
        warning = "UNMATCHED: No student ID or name found; no matching student in app roster."
    elif not student_name:
        student_name = stem.replace("_", " ").strip()[:80]
    return student_id, student_name, warning


@csrf_exempt
@require_POST
def api_bulk_import_homework(request, hw_id: int):
    """Bulk-import student homework submissions from a CSV or folder upload.

    Keeps identical/copied submissions without dismissing them so group work
    can be noted during grading.
    """
    import csv as _csv
    import io as _io

    try:
        assignment = HomeworkAssignment.objects.select_related("course").filter(
            pk=hw_id
        ).first()
        if assignment is None:
            raise NotFoundProblemError(f"HomeworkAssignment {hw_id} not found.")
        _require_course_lecturer(request, assignment.course)

        roster_map = {
            e.student_id: e.full_name
            for e in assignment.course.roster_entries.all()
        }
        imported = []
        skipped = []

        csv_file = request.FILES.get("csv_file")
        if csv_file is not None:
            raw = csv_file.read().decode("utf-8-sig", errors="replace")
            reader = _csv.DictReader(_io.StringIO(raw))
            for idx, row in enumerate(reader, start=1):
                norm = {
                    str(k or "").strip().lower().replace(" ", "_"): str(v or "").strip()
                    for k, v in row.items()
                }
                sid = (
                    norm.get("student_id")
                    or norm.get("id")
                    or norm.get("תז")
                    or ""
                )
                sname = (
                    norm.get("full_name")
                    or norm.get("student_name")
                    or norm.get("name")
                    or roster_map.get(sid, "")
                )
                link = (
                    norm.get("github_url")
                    or norm.get("link")
                    or norm.get("url")
                    or norm.get("submission_url")
                    or ""
                )
                if not sid or not link:
                    skipped.append(f"Row {idx}: missing student_id or link")
                    continue
                sub, _ = HomeworkSubmission.objects.update_or_create(
                    assignment=assignment,
                    student_id=sid,
                    defaults={
                        "student_name": sname or sid,
                        "submission_type": HomeworkSubmission.SubmissionType.GITHUB_URL,
                        "github_url": link,
                        "code_content": "",
                        "fetch_error": "",
                    },
                )
                imported.append({"student_id": sub.student_id, "student_name": sub.student_name})

        import base64 as _b64
        import pathlib
        BINARY_MIME = {
            ".pdf": "application/pdf",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".webp": "image/webp",
        }
        uploaded_files = request.FILES.getlist("files")
        for f in uploaded_files:
            raw_bytes = f.read()
            if not raw_bytes:
                skipped.append(f"{f.name}: empty file")
                continue
            ext = pathlib.Path(f.name).suffix.lower()
            if ext in BINARY_MIME:
                mime = BINARY_MIME[ext]
                sid, sname, warning = _extract_student_identity_from_submission(
                    f.name, "", roster_map
                )
                code_content = f"[[SC_BINARY:{mime}:{f.name}]]" + _b64.b64encode(raw_bytes).decode("ascii")
            else:
                text = raw_bytes.decode("utf-8-sig", errors="replace")
                sid, sname, warning = _extract_student_identity_from_submission(
                    f.name, text, roster_map
                )
                code_content = text
            sub, _ = HomeworkSubmission.objects.update_or_create(
                assignment=assignment,
                student_id=sid,
                defaults={
                    "student_name": sname,
                    "submission_type": HomeworkSubmission.SubmissionType.FILE_OR_TEXT,
                    "github_url": "",
                    "code_content": code_content,
                    "fetch_error": warning,
                },
            )
            imported.append({"student_id": sub.student_id, "student_name": sub.student_name, "warning": warning})

        if csv_file is None and not uploaded_files:
            raise ValidationProblemError(
                "Upload a CSV file ('csv_file') or one or more submission files ('files')."
            )

        return JsonResponse(
            {
                "imported_count": len(imported),
                "imported": imported,
                "skipped": skipped,
            },
            status=200,
        )
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@csrf_exempt
@require_POST
def api_update_homework_submission(request, hw_id: int, sub_id: int):
    """Allow lecturer to edit a student's score and feedback and recalculate class average."""
    try:
        assignment = HomeworkAssignment.objects.select_related("course").filter(
            pk=hw_id
        ).first()
        if assignment is None:
            raise NotFoundProblemError(f"HomeworkAssignment {hw_id} not found.")
        _require_course_lecturer(request, assignment.course)
        sub = assignment.submissions.filter(pk=sub_id).first()
        if sub is None:
            raise NotFoundProblemError(f"HomeworkSubmission {sub_id} not found.")

        data = _json_body(request)
        if "student_id" in data and str(data["student_id"]).strip():
            sub.student_id = str(data["student_id"]).strip()
        if "student_name" in data and str(data["student_name"]).strip():
            sub.student_name = str(data["student_name"]).strip()
        if "clear_warning" in data and data["clear_warning"]:
            sub.fetch_error = ""
        if "score" in data and data["score"] not in (None, ""):
            try:
                score_val = int(data["score"])
            except (TypeError, ValueError) as exc:
                raise ValidationProblemError("Score must be an integer between 0 and 100.") from exc
            if score_val < 0 or score_val > 100:
                raise ValidationProblemError("Score must be between 0 and 100.")
            sub.score = score_val
        if "qualitative_feedback" in data:
            sub.qualitative_feedback = str(data["qualitative_feedback"])
        if "anonymized_peer_insight" in data:
            sub.anonymized_peer_insight = str(data["anonymized_peer_insight"])
        sub.save(update_fields=["student_id", "student_name", "fetch_error", "score", "qualitative_feedback", "anonymized_peer_insight"])

        scored_values = [
            s.score for s in assignment.submissions.exclude(score__isnull=True)
        ]
        avg_score = (
            round(sum(scored_values) / len(scored_values), 1)
            if scored_values
            else 0.0
        )
        cohort = dict(assignment.cohort_summary or {})
        cohort["average_score"] = avg_score
        cohort["evaluated_count"] = len(scored_values)
        assignment.cohort_summary = cohort
        assignment.save(update_fields=["cohort_summary"])

        return JsonResponse(
            {
                "id": sub.id,
                "score": sub.score,
                "qualitative_feedback": sub.qualitative_feedback,
                "anonymized_peer_insight": sub.anonymized_peer_insight,
                "cohort_summary": assignment.cohort_summary,
            },
            status=200,
        )
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@csrf_exempt
@require_POST
def api_publish_homework(request, hw_id: int):
    """Publish graded homework scores and feedback to students."""
    try:
        assignment = HomeworkAssignment.objects.select_related("course").filter(
            pk=hw_id
        ).first()
        if assignment is None:
            raise NotFoundProblemError(f"HomeworkAssignment {hw_id} not found.")
        _require_course_lecturer(request, assignment.course)
        assignment.results_published = True
        assignment.save(update_fields=["results_published"])
        return JsonResponse(
            {"results_published": True, "homework_id": assignment.id},
            status=200,
        )
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@require_GET
def api_my_homework_review(request, hw_id: int):
    try:
        assignment = (
            HomeworkAssignment.objects.select_related("course")
            .filter(pk=hw_id)
            .first()
        )
        if assignment is None:
            raise NotFoundProblemError(f"HomeworkAssignment {hw_id} not found.")
        sid = StudentIdentityValidator.normalize_id_for_lookup(
            _get_student_id_from_request(request)
        )
        _require_course_student_access(request, assignment.course, sid)
        sid = StudentIdentityValidator.validate_israeli_id(sid)
        sub = HomeworkSubmission.objects.filter(
            assignment=assignment, student_id=sid
        ).first()
        if sub is None:
            raise NotFoundProblemError(
                f"No homework submission found for Student ID '{sid}'."
            )
        # Strictly privacy-isolated: zero classmate names, IDs, or links
        resp = JsonResponse(
            {
                "assignment_title": assignment.title,
                "student_id": sub.student_id,
                "student_name": sub.student_name,
                "submission_type": sub.submission_type,
                "analysis_status": assignment.analysis_status,
                "score": sub.score,
                "qualitative_feedback": sub.qualitative_feedback,
                "anonymized_peer_insight": sub.anonymized_peer_insight,
            },
            status=200,
        )
        if not _is_course_lecturer(request, assignment.course):
            _set_student_cookie(resp, sid, student_name=sub.student_name)
        return resp
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@csrf_exempt
@require_http_methods(["POST", "DELETE"])
def api_delete_homework_submission(request, hw_id: int):
    try:
        assignment = (
            HomeworkAssignment.objects.select_related("course")
            .filter(pk=hw_id)
            .first()
        )
        if assignment is None:
            raise NotFoundProblemError(f"HomeworkAssignment {hw_id} not found.")
        data = _json_body(request) if request.body else {}
        sid = StudentIdentityValidator.normalize_id_for_lookup(
            _get_student_id_from_request(request, data)
        )
        _require_course_student_access(request, assignment.course, sid)
        if assignment.is_past_due:
            raise ValidationProblemError(
                "The submission deadline for this assignment has passed."
            )
        sid = StudentIdentityValidator.validate_israeli_id(sid)
        sub = HomeworkSubmission.objects.filter(
            assignment=assignment, student_id=sid
        ).first()
        if sub is None:
            raise NotFoundProblemError(
                f"No homework submission found for Student ID '{sid}'."
            )
        sub.delete()
        return JsonResponse(
            {"deleted": True, "student_id": sid},
            status=200,
        )
    except SmartClassError as exc:
        return _handle_api_error(exc, request)
