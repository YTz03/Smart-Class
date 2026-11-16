import json
import secrets
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import connection
from django.db.models import Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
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

    parsed_doc = None
    if uploaded:
        try:
            parsed_doc = HomeworkDocService.parse_uploaded_document(uploaded)
        except SmartClassError as exc:
            messages.error(request, exc.detail)
            return redirect("course_detail", course_id=course.id)

    hw = HomeworkAssignment(course=course, title=title, prompt=prompt)
    if parsed_doc is not None:
        HomeworkDocService.apply_attachment(hw, parsed_doc, save=False)
    hw.save()
    return redirect("lecturer_homework", hw_id=hw.id)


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
    hw = get_object_or_404(HomeworkAssignment, pk=hw_id)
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


def student_portal_view(request, code: str):
    session = get_object_or_404(
        LectureSession.objects.select_related("course"),
        session_code=code.strip().upper(),
    )
    token = request.GET.get("t", "").strip()
    assignments = session.course.assignments.all()
    return render(
        request,
        "classroom/student_portal.html",
        {
            "session": session,
            "course": session.course,
            "prefill_token": token,
            "assignments": assignments,
        },
    )


def student_homework_view(request, hw_id: int):
    hw = get_object_or_404(
        HomeworkAssignment.objects.select_related("course"),
        pk=hw_id,
    )
    return render(
        request,
        "classroom/student_homework.html",
        {"assignment": hw, "course": hw.course},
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


@require_GET
def api_live_state(request, code: str):
    try:
        session = _get_session_or_404(code)
        is_lecturer = (
            request.user.is_authenticated
            and session.course.lecturer_id == request.user.id
        )
        student_id = request.GET.get("student_id", "").strip()
        search_q = request.GET.get("q", "")
        status_filter = request.GET.get("filter", "all")

        base_url = request.build_absolute_uri("/").rstrip("/")
        token, pin = AttendanceTokenService.generate_token_and_pin(session)
        active_poll = session.polls.filter(is_active=True).first()
        poll_history = [
            ClassroomInteractionService.serialize_poll(
                p, viewer_is_lecturer=is_lecturer, student_id=student_id
            )
            for p in session.polls.filter(is_active=False, closed_at__isnull=False)[:10]
        ]

        payload = {
            "session_code": session.session_code,
            "title": session.title,
            "course_code": session.course.code,
            "course_title": session.course.title,
            "status": session.status,
            "qa_mode": "LIVE" if session.is_active() else "OFFLINE",
            "seconds_remaining": AttendanceTokenService.seconds_remaining(),
            "checked_in_count": session.checked_in_count(),
            "enrolled_count": session.course.roster_count(),
            "pending_count": session.attendance_records.filter(
                approval_status=AttendanceRecord.ApprovalStatus.PENDING
            ).count(),
            "photo_headcount": session.effective_headcount(),
            "photo_headcount_raw": session.photo_headcount,
            "photo_headcount_adjusted": session.photo_headcount_adjusted,
            "qr_vs_photo_gap": session.qr_vs_photo_gap(),
            "active_poll": (
                ClassroomInteractionService.serialize_poll(
                    active_poll,
                    viewer_is_lecturer=is_lecturer,
                    student_id=student_id,
                )
                if active_poll
                else None
            ),
            "poll_history": poll_history,
            "comments": ClassroomInteractionService.serialize_comments(
                session, viewer_is_lecturer=is_lecturer
            ),
            "summary_status": session.summary_status,
            "published_summary": (
                session.video_summary_published
                if session.summary_status == LectureSession.SummaryStatus.PUBLISHED
                else None
            ),
        }

        if is_lecturer:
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
        return JsonResponse(payload, status=200)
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

        record = AttendanceRegistrationService.register_check_in(
            session=session,
            student_id=student_id,
            student_name=student_name,
            candidate_token=candidate,
            device_cookie_id=raw_cookie,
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
        comment = ClassroomInteractionService.post_comment(
            session=session,
            student_id=data.get("student_id", ""),
            student_name=data.get("student_name", ""),
            category=data.get("category", Comment.Category.QUESTION),
            body=data.get("body", ""),
            is_anonymous_to_peers=bool(data.get("is_anonymous_to_peers", False)),
        )
        is_lecturer = (
            request.user.is_authenticated
            and session.course.lecturer_id == request.user.id
        )
        return JsonResponse(
            {
                "id": comment.id,
                "category": comment.category,
                "body": comment.body,
                "author_display": comment.visible_author(for_lecturer=is_lecturer),
                "session_mode": "LIVE" if session.is_active() else "OFFLINE",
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
        is_lecturer = (
            request.user.is_authenticated
            and comment.session.course.lecturer_id == request.user.id
        )
        role = "LECTURER" if is_lecturer else "STUDENT"
        author_id = (
            str(request.user.id) if is_lecturer else data.get("author_id", "")
        )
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
        upvotes = ClassroomInteractionService.upvote_comment(comment_id)
        return JsonResponse({"id": comment_id, "upvotes": upvotes}, status=200)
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
        poll = Poll.objects.filter(pk=poll_id).first()
        if poll is None:
            raise NotFoundProblemError(f"Poll {poll_id} not found.")
        data = _json_body(request)
        result = ClassroomInteractionService.cast_vote(
            poll=poll,
            option_id=data.get("option_id"),
            student_id=data.get("student_id", ""),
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
            uploaded_file = request.FILES["file"]
        else:
            data = _json_body(request)
            transcript_text = data.get("transcript", "")
            uploaded_file = None

        draft = GeminiAIService.generate_session_summary_draft(
            session=session,
            transcript_text=transcript_text,
            uploaded_file=uploaded_file,
        )
        return JsonResponse(
            {"summary_status": session.summary_status, "video_summary_draft": draft},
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
def api_submit_homework(request, hw_id: int):
    try:
        assignment = HomeworkAssignment.objects.filter(pk=hw_id).first()
        if assignment is None:
            raise NotFoundProblemError(f"HomeworkAssignment {hw_id} not found.")
        if request.FILES.get("file"):
            sid = request.POST.get("student_id", "").strip()
            name = request.POST.get("student_name", "").strip()
            github_url = request.POST.get("github_url", "").strip()
            code_content = request.FILES["file"].read().decode(
                "utf-8-sig", errors="replace"
            )
        else:
            data = _json_body(request)
            sid = str(data.get("student_id", "")).strip()
            name = str(data.get("student_name", "")).strip()
            github_url = str(data.get("github_url", "")).strip()
            code_content = str(data.get("code_content", "")).strip()

        if not sid or not name:
            raise ValidationProblemError("Both Student ID and Full Name are required.")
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
        return JsonResponse(
            {
                "id": sub.id,
                "student_id": sub.student_id,
                "student_name": sub.student_name,
                "submission_type": sub.submission_type,
                "github_url": sub.github_url,
            },
            status=201,
        )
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
        updated = GeminiAIService.run_batch_homework_review(assignment)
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


@require_GET
def api_my_homework_review(request, hw_id: int):
    try:
        sid = request.GET.get("student_id", "").strip()
        if not sid:
            raise ValidationProblemError("Query parameter 'student_id' is required.")
        assignment = HomeworkAssignment.objects.filter(pk=hw_id).first()
        if assignment is None:
            raise NotFoundProblemError(f"HomeworkAssignment {hw_id} not found.")
        sub = HomeworkSubmission.objects.filter(
            assignment=assignment, student_id=sid
        ).first()
        if sub is None:
            raise NotFoundProblemError(
                f"No homework submission found for Student ID '{sid}'."
            )
        # Strictly privacy-isolated: zero classmate names, IDs, or links
        return JsonResponse(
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
    except SmartClassError as exc:
        return _handle_api_error(exc, request)
