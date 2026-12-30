"""HTTP views for the AI tutor feature (contracts/http-api.md).

Unlike the older API views these keep Django's CSRF protection: do not add csrf_exempt.
"""

from django.http import HttpResponse, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from classroom.services import (
    HomeworkDocService,
    LessonMaterialService,
    SmartClassError,
)
from classroom.views import (
    _get_session_or_404,
    _get_student_id_from_request,
    _handle_api_error,
    _is_course_lecturer,
    _require_course_lecturer,
    _require_session_student_access,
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
