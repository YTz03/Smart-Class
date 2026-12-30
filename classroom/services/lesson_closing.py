"""Open and close lessons. Tutor chats are deleted in the same transaction."""

from django.db import transaction

from classroom.models import LectureSession
from classroom.services.tutor import TutorService


class LessonClosingService:
    @classmethod
    def close(cls, session: LectureSession) -> None:
        with transaction.atomic():
            locked = TutorService.lock_lesson(session)
            if locked.is_active():
                cls._close_locked(locked)
        cls._copy_status(locked, session)

    @classmethod
    def open(cls, session: LectureSession) -> None:
        with transaction.atomic():
            locked = TutorService.lock_lesson(session)
            if not locked.is_active():
                cls._open_locked(locked)
        cls._copy_status(locked, session)

    @classmethod
    def toggle(cls, session: LectureSession) -> None:
        """Close an open lesson or open a closed one, judged by its status under the lock."""
        with transaction.atomic():
            locked = TutorService.lock_lesson(session)
            if locked.is_active():
                cls._close_locked(locked)
            else:
                cls._open_locked(locked)
        cls._copy_status(locked, session)

    @staticmethod
    def _close_locked(locked: LectureSession) -> None:
        TutorService.delete_lesson_chats(locked)
        locked.close_session()

    @staticmethod
    def _open_locked(locked: LectureSession) -> None:
        # Leftovers exist if the status was changed another way.
        TutorService.delete_lesson_chats(locked)
        locked.reopen_session()

    @staticmethod
    def _copy_status(source: LectureSession, target: LectureSession) -> None:
        target.status = source.status
        target.started_at = source.started_at
        target.closed_at = source.closed_at
