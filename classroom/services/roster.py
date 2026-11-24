import csv
import io
import openpyxl
from django.db import transaction
from django.db.models import Q

from classroom.models import (
    AttendanceRecord,
    Comment,
    CommentReply,
    CommentUpvote,
    Course,
    CourseRosterEntry,
    HomeworkSubmission,
    PollVote,
)
from classroom.services.errors import (
    BadRequestProblemError,
    ConflictProblemError,
    ValidationProblemError,
)
from classroom.services.validators import StudentIdentityValidator

ID_ALIASES = {
    "student id",
    "studentid",
    "id",
    "id number",
    "teudat zehut",
    "תעודת זהות",
    "מספר זהות",
}
NAME_ALIASES = {
    "full name",
    "fullname",
    "student name",
    "name",
    "שם מלא",
    "שם",
}
EMAIL_ALIASES = {"email", "e mail", "mail", "דוא\"ל", "אימייל"}


def _norm_header(value) -> str:
    return (
        str(value or "")
        .lstrip("\ufeff")
        .strip()
        .lower()
        .replace("_", " ")
        .replace("-", " ")
    )


class RosterService:
    @staticmethod
    def find_by_student_id(course: Course, student_id: str) -> CourseRosterEntry | None:
        cleaned = StudentIdentityValidator.normalize_id_for_lookup(student_id)
        if not cleaned:
            return None
        return CourseRosterEntry.objects.filter(
            course=course, student_id=cleaned
        ).first()

    @staticmethod
    def upsert_entry(
        course: Course,
        student_id: str,
        full_name: str,
        email: str = "",
        added_via: str = CourseRosterEntry.AddedVia.ROSTER_UPLOAD,
    ) -> tuple[CourseRosterEntry, bool]:
        sid, name = StudentIdentityValidator.validate_id_and_name(student_id, full_name)
        entry, created = CourseRosterEntry.objects.update_or_create(
            course=course,
            student_id=sid,
            defaults={
                "full_name": name,
                "email": str(email or "").strip(),
                "added_via": added_via,
            },
        )
        return entry, created

    @classmethod
    def _parse_rows(cls, filename: str, raw_bytes: bytes) -> list[list[str]]:
        lower_name = (filename or "").lower()
        if lower_name.endswith(".xlsx"):
            try:
                wb = openpyxl.load_workbook(
                    io.BytesIO(raw_bytes), read_only=True, data_only=True
                )
            except Exception as exc:
                raise BadRequestProblemError(f"Invalid .xlsx workbook: {exc}") from exc
            ws = wb.active
            return [
                ["" if cell is None else str(cell).strip() for cell in row]
                for row in ws.iter_rows(values_only=True)
            ]

        if lower_name.endswith(".csv") or not lower_name:
            try:
                text = raw_bytes.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = raw_bytes.decode("latin-1")
            lines = text.splitlines()
            if not lines:
                return []
            sample = "\n".join(lines[:5])
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
            except csv.Error:
                dialect = csv.excel
            reader = csv.reader(io.StringIO(text), dialect)
            return [[str(c).strip() for c in row] for row in reader]

        raise BadRequestProblemError(
            "Unsupported roster format. Please upload a .csv or .xlsx file."
        )

    @classmethod
    def import_roster_file(cls, course: Course, uploaded_file) -> dict:
        if uploaded_file is None:
            raise BadRequestProblemError("No roster file was uploaded.")
        raw_bytes = uploaded_file.read()
        rows = cls._parse_rows(getattr(uploaded_file, "name", "roster.csv"), raw_bytes)
        non_empty = [r for r in rows if any(cell.strip() for cell in r)]
        if not non_empty:
            raise BadRequestProblemError("Uploaded roster file is empty.")

        headers = [_norm_header(h) for h in non_empty[0]]
        id_col = next((i for i, h in enumerate(headers) if h in ID_ALIASES), None)
        name_col = next((i for i, h in enumerate(headers) if h in NAME_ALIASES), None)
        email_col = next((i for i, h in enumerate(headers) if h in EMAIL_ALIASES), None)

        if id_col is None or name_col is None:
            raise BadRequestProblemError(
                "Roster must include both 'Student ID' and 'Full Name' columns."
            )

        imported = 0
        updated = 0
        invalid_rows = []
        parsed_entries = []
        for row_num, row in enumerate(non_empty[1:], start=2):
            sid = row[id_col].strip() if id_col < len(row) else ""
            name = row[name_col].strip() if name_col < len(row) else ""
            email = (
                row[email_col].strip()
                if email_col is not None and email_col < len(row)
                else ""
            )
            try:
                norm_sid, norm_name = StudentIdentityValidator.validate_id_and_name(
                    sid, name
                )
            except ValidationProblemError as exc:
                invalid_rows.append(f"{row_num} ({exc.detail})")
                continue
            parsed_entries.append((norm_sid, norm_name, email))

        if invalid_rows:
            raise BadRequestProblemError(
                f"Invalid Student ID or Full Name on row(s): {'; '.join(invalid_rows)}"
            )

        with transaction.atomic():
            for sid, name, email in parsed_entries:
                _, created = cls.upsert_entry(
                    course=course,
                    student_id=sid,
                    full_name=name,
                    email=email,
                    added_via=CourseRosterEntry.AddedVia.ROSTER_UPLOAD,
                )
                if created:
                    imported += 1
                else:
                    updated += 1

        return {
            "imported": imported,
            "updated": updated,
            "total": course.roster_count(),
        }

    @staticmethod
    def serialize_entry(entry: CourseRosterEntry) -> dict:
        return {
            "id": entry.id,
            "student_id": entry.student_id,
            "full_name": entry.full_name,
            "email": entry.email,
            "added_via": entry.added_via,
        }

    @staticmethod
    def list_entries(course: Course, search_q: str = "") -> list[CourseRosterEntry]:
        qs = CourseRosterEntry.objects.filter(course=course)
        cleaned = str(search_q or "").strip()
        if cleaned:
            qs = qs.filter(
                Q(student_id__icontains=cleaned)
                | Q(full_name__icontains=cleaned)
                | Q(email__icontains=cleaned)
            )
        return list(qs.order_by("full_name", "student_id"))

    @staticmethod
    def add_manual_entry(
        course: Course, student_id: str, full_name: str, email: str = ""
    ) -> CourseRosterEntry:
        sid, name = StudentIdentityValidator.validate_id_and_name(student_id, full_name)
        cleaned_email = str(email or "").strip()
        if CourseRosterEntry.objects.filter(course=course, student_id=sid).exists():
            raise ConflictProblemError(
                f"Student ID '{sid}' is already on this course roster."
            )
        return CourseRosterEntry.objects.create(
            course=course,
            student_id=sid,
            full_name=name,
            email=cleaned_email,
            added_via=CourseRosterEntry.AddedVia.MANUAL_ENTRY,
        )

    @staticmethod
    def update_entry(
        entry: CourseRosterEntry, student_id: str, full_name: str, email: str = ""
    ) -> CourseRosterEntry:
        sid, name = StudentIdentityValidator.validate_id_and_name(student_id, full_name)
        cleaned_email = str(email or "").strip()
        course = entry.course
        old_sid = entry.student_id
        if (
            CourseRosterEntry.objects.filter(course=course, student_id=sid)
            .exclude(pk=entry.pk)
            .exists()
        ):
            raise ConflictProblemError(
                f"Another student on this roster already uses Student ID '{sid}'."
            )
        with transaction.atomic():
            entry.student_id = sid
            entry.full_name = name
            entry.email = cleaned_email
            entry.save(update_fields=["student_id", "full_name", "email"])

            att_scope = AttendanceRecord.objects.filter(session__course=course).filter(
                Q(student_id=old_sid) | Q(roster_entry=entry)
            )
            if sid != old_sid:
                conflict_session_ids = list(
                    att_scope.exclude(student_id=sid).values_list("session_id", flat=True)
                )
                if conflict_session_ids:
                    AttendanceRecord.objects.filter(
                        session_id__in=conflict_session_ids, student_id=sid
                    ).delete()
                att_scope.update(
                    student_id=sid,
                    student_name=name,
                    roster_entry=entry,
                    not_on_roster=False,
                )

                hw_conflict_ids = list(
                    HomeworkSubmission.objects.filter(
                        assignment__course=course, student_id=old_sid
                    ).values_list("assignment_id", flat=True)
                )
                if hw_conflict_ids:
                    HomeworkSubmission.objects.filter(
                        assignment_id__in=hw_conflict_ids, student_id=sid
                    ).delete()
                HomeworkSubmission.objects.filter(
                    assignment__course=course, student_id=old_sid
                ).update(student_id=sid, student_name=name)

                Comment.objects.filter(
                    session__course=course, student_id=old_sid
                ).update(student_id=sid, student_name=name)
                CommentReply.objects.filter(
                    comment__session__course=course,
                    author_role=CommentReply.AuthorRole.STUDENT,
                    author_id=old_sid,
                ).update(author_id=sid, author_name=name)

                for upvote in CommentUpvote.objects.filter(
                    comment__session__course=course, student_id=old_sid
                ).select_related("comment"):
                    if CommentUpvote.objects.filter(
                        comment=upvote.comment, student_id=sid
                    ).exists():
                        comment = upvote.comment
                        upvote.delete()
                        comment.upvotes = CommentUpvote.objects.filter(
                            comment=comment
                        ).count()
                        comment.save(update_fields=["upvotes"])
                    else:
                        upvote.student_id = sid
                        upvote.save(update_fields=["student_id"])

                for vote in PollVote.objects.filter(
                    poll__session__course=course, student_id=old_sid
                ).select_related("poll", "option"):
                    if PollVote.objects.filter(
                        poll=vote.poll, student_id=sid
                    ).exists():
                        opt = vote.option
                        vote.delete()
                        opt.vote_count = PollVote.objects.filter(option=opt).count()
                        opt.save(update_fields=["vote_count"])
                    else:
                        vote.student_id = sid
                        vote.save(update_fields=["student_id"])
            else:
                att_scope.update(
                    student_name=name, roster_entry=entry, not_on_roster=False
                )
                HomeworkSubmission.objects.filter(
                    assignment__course=course, student_id=sid
                ).update(student_name=name)
                Comment.objects.filter(
                    session__course=course, student_id=sid
                ).update(student_name=name)
                CommentReply.objects.filter(
                    comment__session__course=course,
                    author_role=CommentReply.AuthorRole.STUDENT,
                    author_id=sid,
                ).update(author_name=name)
        return entry

    @staticmethod
    def delete_entry(entry: CourseRosterEntry) -> None:
        with transaction.atomic():
            course = entry.course
            sid = entry.student_id
            AttendanceRecord.objects.filter(
                Q(session__course=course) & (Q(student_id=sid) | Q(roster_entry=entry))
            ).delete()
            HomeworkSubmission.objects.filter(
                assignment__course=course, student_id=sid
            ).delete()
            entry.delete()

    @staticmethod
    def clear_roster(course: Course) -> int:
        with transaction.atomic():
            roster_sids = list(
                CourseRosterEntry.objects.filter(course=course).values_list(
                    "student_id", flat=True
                )
            )
            att_filter = Q(roster_entry__course=course)
            if roster_sids:
                att_filter = att_filter | Q(student_id__in=roster_sids)
            AttendanceRecord.objects.filter(Q(session__course=course) & att_filter).delete()
            if roster_sids:
                HomeworkSubmission.objects.filter(
                    assignment__course=course, student_id__in=roster_sids
                ).delete()
            deleted_count, _ = CourseRosterEntry.objects.filter(course=course).delete()
            return deleted_count
