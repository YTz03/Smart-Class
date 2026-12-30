from django.http import JsonResponse


class SmartClassError(Exception):
    status: int = 400
    title: str = "Request Error"
    error_code: str = "BAD_REQUEST"
    type_uri: str = "https://smartclass.local/errors/bad-request"

    def __init__(self, detail: str, status: int | None = None, error_code: str | None = None):
        super().__init__(detail)
        self.detail = detail
        if status is not None:
            self.status = status
        if error_code is not None:
            self.error_code = error_code


class ValidationProblemError(SmartClassError):
    status = 422
    title = "Validation Error"
    error_code = "VALIDATION_ERROR"
    type_uri = "https://smartclass.local/errors/validation-error"


class BadRequestProblemError(SmartClassError):
    status = 400
    title = "Bad Request"
    error_code = "BAD_REQUEST"
    type_uri = "https://smartclass.local/errors/bad-request"


class ConflictProblemError(SmartClassError):
    status = 409
    title = "Conflict"
    error_code = "CONFLICT"
    type_uri = "https://smartclass.local/errors/conflict"


class ForbiddenProblemError(SmartClassError):
    status = 403
    title = "Forbidden"
    error_code = "FORBIDDEN"
    type_uri = "https://smartclass.local/errors/forbidden"


class NotFoundProblemError(SmartClassError):
    status = 404
    title = "Resource Not Found"
    error_code = "NOT_FOUND"
    type_uri = "https://smartclass.local/errors/not-found"


class TokenExpiredError(SmartClassError):
    status = 401
    title = "Attendance Token Expired or Invalid"
    error_code = "TOKEN_EXPIRED"
    type_uri = "https://smartclass.local/errors/token-expired"


class DeviceLockedError(SmartClassError):
    status = 409
    title = "Device Locked to Another Student"
    error_code = "DEVICE_LOCKED"
    type_uri = "https://smartclass.local/errors/device-locked"


class DuplicateCheckInError(SmartClassError):
    status = 409
    title = "Already Checked In"
    error_code = "ALREADY_CHECKED_IN"
    type_uri = "https://smartclass.local/errors/already-checked-in"


class SessionClosedError(SmartClassError):
    status = 409
    title = "Session Closed"
    error_code = "SESSION_CLOSED"
    type_uri = "https://smartclass.local/errors/session-closed"


class DuplicateVoteError(SmartClassError):
    status = 409
    title = "Already Voted"
    error_code = "ALREADY_VOTED"
    type_uri = "https://smartclass.local/errors/already-voted"


class PollClosedError(SmartClassError):
    status = 409
    title = "Poll Closed"
    error_code = "POLL_CLOSED"
    type_uri = "https://smartclass.local/errors/poll-closed"


class UnreadablePhotoError(SmartClassError):
    status = 422
    title = "Unreadable Classroom Photo"
    error_code = "UNREADABLE_PHOTO"
    type_uri = "https://smartclass.local/errors/unreadable-photo"


class GitHubRepoError(SmartClassError):
    status = 404
    title = "GitHub Repository Unavailable"
    error_code = "GITHUB_REPO_UNAVAILABLE"
    type_uri = "https://smartclass.local/errors/github-repo-unavailable"


class GeminiUnavailableError(SmartClassError):
    status = 503
    title = "Gemini AI Service Unavailable"
    error_code = "GEMINI_UNAVAILABLE"
    type_uri = "https://smartclass.local/errors/gemini-unavailable"


class TutorLessonClosedError(SmartClassError):
    status = 409
    title = "Lesson Not Open"
    error_code = "TUTOR_LESSON_CLOSED"
    type_uri = "https://smartclass.local/errors/tutor-lesson-closed"


class TutorNoMaterialsError(SmartClassError):
    status = 409
    title = "Lesson Has No Materials"
    error_code = "TUTOR_NO_MATERIALS"
    type_uri = "https://smartclass.local/errors/tutor-no-materials"


class TutorAnswerInProgressError(SmartClassError):
    status = 409
    title = "Answer In Progress"
    error_code = "TUTOR_ANSWER_IN_PROGRESS"
    type_uri = "https://smartclass.local/errors/tutor-answer-in-progress"


class TutorDraftNotAvailableError(SmartClassError):
    status = 409
    title = "Draft Not Available"
    error_code = "TUTOR_DRAFT_NOT_AVAILABLE"
    type_uri = "https://smartclass.local/errors/tutor-draft-not-available"


class TutorDailyLimitError(SmartClassError):
    status = 429
    title = "Daily Limit Reached"
    error_code = "TUTOR_DAILY_LIMIT"
    type_uri = "https://smartclass.local/errors/tutor-daily-limit"


class TutorBusyError(SmartClassError):
    status = 503
    title = "Tutor Busy"
    error_code = "TUTOR_BUSY"
    type_uri = "https://smartclass.local/errors/tutor-busy"


class ProblemDetailsErrorHandler:
    @staticmethod
    def build_payload(
        error: SmartClassError, instance: str = ""
    ) -> dict:
        payload = {
            "type": error.type_uri,
            "title": error.title,
            "status": error.status,
            "detail": error.detail,
            "error_code": error.error_code,
        }
        if instance:
            payload["instance"] = instance
        return payload

    @classmethod
    def to_response(cls, error: SmartClassError, request=None) -> JsonResponse:
        instance = request.path if request is not None else ""
        return JsonResponse(
            cls.build_payload(error, instance=instance),
            status=error.status,
            content_type="application/problem+json",
        )
