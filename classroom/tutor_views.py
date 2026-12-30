"""HTTP views for the AI tutor feature (contracts/http-api.md).

Unlike the older API views these keep Django's CSRF protection: do not add csrf_exempt.
"""

import datetime
import secrets
import uuid

from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from classroom.models import ConfusionSummary
from classroom.services import (
    HomeworkDocService,
    LessonMaterialService,
    SmartClassError,
    TutorService,
    ValidationProblemError,
)
from classroom.views import (
    _get_session_or_404,
    _get_student_id_from_request,
    _get_tutor_key,
    _handle_api_error,
    _is_course_lecturer,
    _json_body,
    _require_course_lecturer,
    _require_session_student_access,
    _set_tutor_key_cookie,
)


def _reader_is_lecturer(request, session) -> bool:
    """Allow a read, and tell whether it is the lecturer's view or a student's.

    `?portal=student` selects the student view even in the lecturer's browser.
    """
    portal_mode = request.GET.get("portal", "").strip().lower()
    if portal_mode != "student" and _is_course_lecturer(request, session.course):
        return True
    _require_session_student_access(
        request, session, _get_student_id_from_request(request)
    )
    return False


@never_cache
@require_http_methods(["GET", "POST"])
def lesson_materials_view(request, code: str):
    try:
        session = _get_session_or_404(code)
        if request.method == "POST":
            _require_course_lecturer(request, session.course)
            material = LessonMaterialService.add(session, request.FILES.get("file"))
            return JsonResponse(
                LessonMaterialService.serialize(material, for_lecturer=True),
                status=201,
            )
        is_lecturer = _reader_is_lecturer(request, session)
        materials = LessonMaterialService.list_for(session, with_pages=is_lecturer)
        return JsonResponse(
            {
                "materials": [
                    LessonMaterialService.serialize(m, for_lecturer=is_lecturer)
                    for m in materials
                ]
            }
        )
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@never_cache
@require_http_methods(["DELETE"])
def lesson_material_view(request, code: str, material_id: int):
    try:
        session = _get_session_or_404(code)
        _require_course_lecturer(request, session.course)
        LessonMaterialService.remove(session, material_id)
        return HttpResponse(status=204)
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


@never_cache
@require_GET
def lesson_material_download_view(request, code: str, material_id: int):
    try:
        session = _get_session_or_404(code)
        _reader_is_lecturer(request, session)
        material = LessonMaterialService.get(session, material_id)
    except SmartClassError as exc:
        return _handle_api_error(exc, request)
    response = HttpResponse(bytes(material.data), content_type=material.content_type)
    response["Content-Disposition"] = HomeworkDocService.build_content_disposition(
        material.name, as_attachment=True
    )
    response["X-Content-Type-Options"] = "nosniff"
    return response


# A summary pending this long is shown as failed: its thread is gone.
SUMMARY_PENDING_LIMIT = datetime.timedelta(minutes=5)


def _serialize_summary(summary: ConfusionSummary) -> dict:
    status = summary.status
    if (
        status == ConfusionSummary.Status.PENDING
        and timezone.now() - summary.created_at >= SUMMARY_PENDING_LIMIT
    ):
        status = ConfusionSummary.Status.FAILED
    return {
        "status": status,
        "created_at": summary.created_at.astimezone(datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        ),
        "topics": summary.topics,
    }


@never_cache
@require_GET
def confusion_summaries_view(request, code: str):
    try:
        session = _get_session_or_404(code)
        _require_course_lecturer(request, session.course)
        summaries = session.confusion_summaries.order_by("-created_at", "-id")
        return JsonResponse(
            {"summaries": [_serialize_summary(summary) for summary in summaries]}
        )
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


def _tutor_student_id(request, session) -> str:
    student_id = _get_student_id_from_request(request)
    _require_session_student_access(request, session, student_id)
    return student_id


@never_cache
@ensure_csrf_cookie
@require_http_methods(["GET", "DELETE"])
def tutor_chat_view(request, code: str):
    try:
        session = _get_session_or_404(code)
        student_id = _tutor_student_id(request, session)
        key = _get_tutor_key(request)
        if request.method == "DELETE":
            if key:
                TutorService.delete_chat(session, student_id, key)
            return HttpResponse(status=204)
        new_key = "" if key else secrets.token_urlsafe(32)
        response = JsonResponse(TutorService.state(session, student_id, key or new_key))
        if new_key:
            _set_tutor_key_cookie(response, new_key)
        return response
    except SmartClassError as exc:
        return _handle_api_error(exc, request)


def _tutor_request_data(request) -> dict:
    data = _json_body(request)
    if not isinstance(data, dict):
        raise ValidationProblemError("The request body must be a JSON object.")
    return data


def _uuid_field(data: dict, name: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(data.get(name, "")))
    except ValueError as exc:
        raise ValidationProblemError(f"{name} must be a UUID.") from exc


@never_cache
@require_POST
def tutor_message_view(request, code: str):
    new_key = ""
    try:
        session = _get_session_or_404(code)
        student_id = _tutor_student_id(request, session)
        data = _tutor_request_data(request)
        request_id = _uuid_field(data, "request_id")
        key = _get_tutor_key(request)
        if not key:
            key = new_key = secrets.token_urlsafe(32)
        reply = TutorService.ask(session, student_id, key, request_id, data.get("body"))
        response = JsonResponse(
            {**reply.message, "remaining_today": reply.remaining_today},
            status=200 if reply.replay else 201,
        )
    except SmartClassError as exc:
        response = _handle_api_error(exc, request)
    # Set on errors too: a chat may already exist under this key.
    if new_key:
        _set_tutor_key_cookie(response, new_key)
    return response


@never_cache
@require_POST
def tutor_draft_view(request, code: str):
    try:
        session = _get_session_or_404(code)
        student_id = _tutor_student_id(request, session)
        request_id = _uuid_field(_tutor_request_data(request), "request_id")
        # Without a key there is no chat, so no new key is made here.
        draft = TutorService.draft(session, student_id, _get_tutor_key(request), request_id)
    except SmartClassError as exc:
        return _handle_api_error(exc, request)
    return JsonResponse(
        {
            "draft_id": str(draft.draft_id),
            "body": draft.body,
            "remaining_today": draft.remaining_today,
        },
        status=201,
    )


@never_cache
@require_POST
def tutor_draft_approve_view(request, code: str):
    try:
        session = _get_session_or_404(code)
        student_id = _tutor_student_id(request, session)
        data = _tutor_request_data(request)
        comment = TutorService.approve_draft(
            session,
            student_id,
            _get_tutor_key(request),
            _uuid_field(data, "draft_id"),
            # The name and the anonymous choice follow the Q&A endpoint.
            student_name=data.get("student_name", ""),
            body=data.get("body"),
            is_anonymous_to_peers=bool(data.get("is_anonymous_to_peers", False)),
        )
    except SmartClassError as exc:
        return _handle_api_error(exc, request)
    return JsonResponse({"id": comment.id}, status=201)
