import datetime
import hashlib
from django.db import IntegrityError, transaction
from django.utils import timezone

from classroom.models import AttendanceRecord, LectureSession
from classroom.services.attendance_token import AttendanceTokenService
from classroom.services.errors import (
    DeviceLockedError,
    DuplicateCheckInError,
    SessionClosedError,
    TokenExpiredError,
    ValidationProblemError,
)
from classroom.services.roster import RosterService
from classroom.services.validators import StudentIdentityValidator


class AttendanceRegistrationService:
    DEVICE_COOKIE_NAME = "smartclass_device"

    @staticmethod
    def hash_device_token(raw_cookie_id: str) -> str:
        if not raw_cookie_id:
            return ""
        return hashlib.sha256(raw_cookie_id.encode("utf-8")).hexdigest()

    @classmethod
    def register_check_in(
        cls,
        session: LectureSession,
        student_id: str,
        student_name: str,
        candidate_token: str,
        device_cookie_id: str = "",
        timestamp: float | None = None,
        extra_qr_grace: bool = False,
    ) -> AttendanceRecord:
        sid, name = StudentIdentityValidator.validate_id_and_name(
            student_id, student_name
        )

        if not session.is_active():
            raise SessionClosedError(
                f"Session {session.session_code} is closed for new check-ins."
            )

        is_valid, method = AttendanceTokenService.verify_token_or_pin(
            session,
            candidate_token,
            timestamp=timestamp,
            extra_qr_grace=extra_qr_grace,
        )
        if not is_valid or method is None:
            raise TokenExpiredError(
                "Attendance QR token or 4-digit PIN has expired or is invalid. Please re-scan."
            )

        cookie_hash = cls.hash_device_token(device_cookie_id)
        if cookie_hash:
            conflict = (
                AttendanceRecord.objects.filter(
                    session=session, device_cookie_hash=cookie_hash
                )
                .exclude(student_id=sid)
                .exists()
            )
            if conflict:
                raise DeviceLockedError(
                    "This device has already checked in another Student ID for this session."
                )

        roster_entry = RosterService.find_by_student_id(session.course, sid)
        if roster_entry is not None:
            approval_status = AttendanceRecord.ApprovalStatus.APPROVED
            not_on_roster = False
        else:
            approval_status = AttendanceRecord.ApprovalStatus.PENDING
            not_on_roster = True

        now_dt = (
            timezone.now()
            if timestamp is None
            else datetime.datetime.fromtimestamp(timestamp, tz=datetime.timezone.utc)
        )
        elapsed_sec = (now_dt - session.started_at).total_seconds()
        status = (
            AttendanceRecord.Status.LATE
            if elapsed_sec > session.late_cutoff_minutes * 60
            else AttendanceRecord.Status.PRESENT
        )

        try:
            with transaction.atomic():
                record = AttendanceRecord.objects.create(
                    session=session,
                    student_id=sid,
                    student_name=name,
                    roster_entry=roster_entry,
                    status=status,
                    approval_status=approval_status,
                    not_on_roster=not_on_roster,
                    check_in_method=method,
                    device_cookie_hash=cookie_hash,
                    checked_in_at=now_dt,
                )
        except IntegrityError as exc:
            raise DuplicateCheckInError(
                f"Student {sid} has already checked in for session {session.session_code}."
            ) from exc

        return record

    @classmethod
    def moderate_pending(
        cls,
        record: AttendanceRecord,
        approve: bool,
        add_to_roster: bool = False,
    ) -> AttendanceRecord | None:
        from classroom.models import CourseRosterEntry

        with transaction.atomic():
            if approve:
                record.approval_status = AttendanceRecord.ApprovalStatus.APPROVED
                if add_to_roster and record.roster_entry is None:
                    entry, _ = RosterService.upsert_entry(
                        course=record.session.course,
                        student_id=record.student_id,
                        full_name=record.student_name,
                        added_via=CourseRosterEntry.AddedVia.MANUAL_APPROVAL,
                    )
                    record.roster_entry = entry
                    record.not_on_roster = False
                record.save(
                    update_fields=["approval_status", "roster_entry", "not_on_roster"]
                )
                return record

            is_on_roster = (
                (record.roster_entry_id is not None and not record.not_on_roster)
                or CourseRosterEntry.objects.filter(
                    course=record.session.course, student_id=record.student_id
                ).exists()
            )
            if not is_on_roster:
                record.delete()
                return None

            record.approval_status = AttendanceRecord.ApprovalStatus.REJECTED
            record.save(update_fields=["approval_status"])
            return record

    @classmethod
    def set_manual_status(
        cls,
        session: LectureSession,
        student_id: str,
        student_name: str,
        status: str,
    ) -> AttendanceRecord:
        valid_statuses = {
            AttendanceRecord.Status.PRESENT,
            AttendanceRecord.Status.LATE,
            AttendanceRecord.Status.ABSENT,
        }
        normalized_status = str(status or "").strip().upper()
        if normalized_status not in valid_statuses:
            raise ValidationProblemError(
                f"Invalid attendance status '{status}'. Allowed: PRESENT, LATE, ABSENT."
            )

        from classroom.models import CourseRosterEntry

        raw_sid = str(student_id or "").strip()
        norm_sid = StudentIdentityValidator.normalize_id_for_lookup(raw_sid)
        roster_entry = RosterService.find_by_student_id(session.course, raw_sid)
        if roster_entry is None and raw_sid:
            roster_entry = CourseRosterEntry.objects.filter(
                course=session.course, student_id=raw_sid
            ).first()
        existing_rec = None
        if roster_entry is None and raw_sid:
            existing_rec = AttendanceRecord.objects.filter(
                session=session, student_id__in=[raw_sid, norm_sid]
            ).first()

        raw_name = str(student_name or "").strip()
        if roster_entry is not None:
            sid = roster_entry.student_id
            if raw_name:
                try:
                    resolved_name = StudentIdentityValidator.validate_full_name(raw_name)
                except ValidationProblemError:
                    resolved_name = roster_entry.full_name
            else:
                resolved_name = roster_entry.full_name
        elif existing_rec is not None:
            sid = existing_rec.student_id
            if raw_name:
                try:
                    resolved_name = StudentIdentityValidator.validate_full_name(raw_name)
                except ValidationProblemError:
                    resolved_name = existing_rec.student_name
            else:
                resolved_name = existing_rec.student_name
        else:
            sid = StudentIdentityValidator.validate_israeli_id(student_id)
            resolved_name = StudentIdentityValidator.validate_full_name(raw_name)

        record, _ = AttendanceRecord.objects.update_or_create(
            session=session,
            student_id=sid,
            defaults={
                "student_name": resolved_name,
                "roster_entry": roster_entry,
                "status": normalized_status,
                "approval_status": AttendanceRecord.ApprovalStatus.APPROVED,
                "not_on_roster": roster_entry is None,
                "check_in_method": AttendanceRecord.CheckInMethod.LECTURER_MANUAL,
            },
        )
        return record
