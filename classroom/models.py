import secrets
import string
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

LecturerUser = get_user_model()


def generate_session_code(length: int = 6) -> str:
    alphabet = string.ascii_uppercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def generate_hmac_secret() -> str:
    return secrets.token_hex(32)


class Course(models.Model):
    lecturer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="courses",
    )
    code = models.CharField(max_length=32)
    title = models.CharField(max_length=200)
    semester = models.CharField(max_length=64, default="2026-A")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "code"]
        constraints = [
            models.UniqueConstraint(
                fields=["lecturer", "code", "semester"],
                name="unique_lecturer_course_semester",
            )
        ]

    def __str__(self) -> str:
        return f"{self.code} - {self.title} ({self.semester})"

    def roster_count(self) -> int:
        return self.roster_entries.count()

    def completed_sessions(self):
        return self.sessions.filter(status=LectureSession.Status.CLOSED).order_by(
            "session_date", "started_at"
        )


class CourseRosterEntry(models.Model):
    class AddedVia(models.TextChoices):
        ROSTER_UPLOAD = "ROSTER_UPLOAD", "Roster Upload"
        MANUAL_ENTRY = "MANUAL_ENTRY", "Manual Entry"
        MANUAL_APPROVAL = "MANUAL_APPROVAL", "Manual Approval"

    course = models.ForeignKey(
        Course, on_delete=models.CASCADE, related_name="roster_entries"
    )
    student_id = models.CharField(max_length=32, db_index=True)
    full_name = models.CharField(max_length=200)
    email = models.EmailField(blank=True, default="")
    added_via = models.CharField(
        max_length=24, choices=AddedVia.choices, default=AddedVia.ROSTER_UPLOAD
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["full_name", "student_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["course", "student_id"],
                name="unique_course_roster_student",
            )
        ]

    def __str__(self) -> str:
        return f"{self.full_name} ({self.student_id})"


class LectureSession(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active (LIVE)"
        CLOSED = "CLOSED", "Closed (OFFLINE)"

    class SummaryStatus(models.TextChoices):
        NONE = "NONE", "None"
        DRAFT = "DRAFT", "Draft"
        PUBLISHED = "PUBLISHED", "Published"

    course = models.ForeignKey(
        Course, on_delete=models.CASCADE, related_name="sessions"
    )
    session_code = models.CharField(max_length=16, unique=True, blank=True)
    title = models.CharField(max_length=200)
    session_date = models.DateField(default=timezone.localdate)
    hmac_secret = models.CharField(max_length=128, blank=True)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.ACTIVE
    )
    started_at = models.DateTimeField(default=timezone.now)
    closed_at = models.DateTimeField(null=True, blank=True)
    late_cutoff_minutes = models.PositiveIntegerField(default=15)

    # Part 1 Photo Headcount (raw image is never stored)
    photo_headcount = models.PositiveIntegerField(null=True, blank=True)
    photo_headcount_adjusted = models.PositiveIntegerField(null=True, blank=True)
    photo_counted_at = models.DateTimeField(null=True, blank=True)

    # Part 5 Gemini 3.5 Flash-Lite Video/Transcript Summary (Draft -> Publish)
    video_summary_draft = models.JSONField(null=True, blank=True)
    video_summary_published = models.JSONField(null=True, blank=True)
    teaching_review = models.JSONField(null=True, blank=True)
    summary_status = models.CharField(
        max_length=16, choices=SummaryStatus.choices, default=SummaryStatus.NONE
    )

    class Meta:
        ordering = ["-started_at"]

    def save(self, *args, **kwargs):
        if not self.hmac_secret:
            self.hmac_secret = generate_hmac_secret()
        if not self.session_code:
            candidate = generate_session_code()
            while LectureSession.objects.filter(session_code=candidate).exists():
                candidate = generate_session_code()
            self.session_code = candidate
        else:
            self.session_code = self.session_code.strip().upper()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"[{self.session_code}] {self.title}"

    def is_active(self) -> bool:
        return self.status == self.Status.ACTIVE

    def effective_headcount(self) -> int | None:
        if self.photo_headcount_adjusted is not None:
            return self.photo_headcount_adjusted
        return self.photo_headcount

    def checked_in_count(self) -> int:
        return self.attendance_records.exclude(
            approval_status=AttendanceRecord.ApprovalStatus.REJECTED
        ).filter(
            status__in=[AttendanceRecord.Status.PRESENT, AttendanceRecord.Status.LATE]
        ).count()

    def qr_vs_photo_gap(self) -> int | None:
        headcount = self.effective_headcount()
        if headcount is None:
            return None
        return headcount - self.checked_in_count()

    def close_session(self) -> None:
        self.status = self.Status.CLOSED
        self.closed_at = timezone.now()
        self.save(update_fields=["status", "closed_at"])

    def reopen_session(self) -> None:
        update_fields = ["status", "closed_at"]
        if self.closed_at is None:
            self.started_at = timezone.now()
            update_fields.append("started_at")
        self.status = self.Status.ACTIVE
        self.closed_at = None
        self.save(update_fields=update_fields)


class AttendanceRecord(models.Model):
    class Status(models.TextChoices):
        PRESENT = "PRESENT", "Present"
        LATE = "LATE", "Late"
        ABSENT = "ABSENT", "Absent"

    class ApprovalStatus(models.TextChoices):
        APPROVED = "APPROVED", "Approved"
        PENDING = "PENDING", "Pending Approval"
        REJECTED = "REJECTED", "Rejected"

    class CheckInMethod(models.TextChoices):
        QR_SCAN = "QR_SCAN", "QR Scan"
        MANUAL_PIN = "MANUAL_PIN", "4-Digit PIN"
        LECTURER_MANUAL = "LECTURER_MANUAL", "Lecturer Manual"

    session = models.ForeignKey(
        LectureSession, on_delete=models.CASCADE, related_name="attendance_records"
    )
    student_id = models.CharField(max_length=32, db_index=True)
    student_name = models.CharField(max_length=200)
    roster_entry = models.ForeignKey(
        CourseRosterEntry,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="attendance_records",
    )
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.PRESENT
    )
    approval_status = models.CharField(
        max_length=16, choices=ApprovalStatus.choices, default=ApprovalStatus.APPROVED
    )
    not_on_roster = models.BooleanField(default=False)
    check_in_method = models.CharField(
        max_length=24, choices=CheckInMethod.choices, default=CheckInMethod.QR_SCAN
    )
    device_cookie_hash = models.CharField(max_length=128, blank=True, default="")
    checked_in_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["checked_in_at", "student_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["session", "student_id"],
                name="unique_session_student_attendance",
            )
        ]

    def __str__(self) -> str:
        return f"{self.student_name} ({self.student_id}) - {self.status}/{self.approval_status}"


class Comment(models.Model):
    class Category(models.TextChoices):
        QUESTION = "QUESTION", "Question"
        SUGGESTION = "SUGGESTION", "Suggestion"

    session = models.ForeignKey(
        LectureSession, on_delete=models.CASCADE, related_name="comments"
    )
    student_id = models.CharField(max_length=32)
    student_name = models.CharField(max_length=200)
    category = models.CharField(
        max_length=16, choices=Category.choices, default=Category.QUESTION
    )
    body = models.TextField()
    is_anonymous_to_peers = models.BooleanField(default=False)
    is_pinned = models.BooleanField(default=False)
    pinned_at = models.DateTimeField(null=True, blank=True)
    is_resolved = models.BooleanField(default=False)
    is_hidden = models.BooleanField(default=False)
    upvotes = models.PositiveIntegerField(default=0)
    submitted_during_live = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-is_pinned", "-upvotes", "-created_at"]

    def visible_author(self, for_lecturer: bool = False) -> str:
        if for_lecturer:
            return f"{self.student_name} ({self.student_id})"
        if self.is_anonymous_to_peers:
            return "Anonymous Peer"
        return self.student_name

    def __str__(self) -> str:
        return f"[{self.category}] {self.student_name}: {self.body[:40]}"


class CommentReply(models.Model):
    class AuthorRole(models.TextChoices):
        STUDENT = "STUDENT", "Student"
        LECTURER = "LECTURER", "Lecturer"

    comment = models.ForeignKey(
        Comment, on_delete=models.CASCADE, related_name="replies"
    )
    author_role = models.CharField(
        max_length=16, choices=AuthorRole.choices, default=AuthorRole.STUDENT
    )
    author_id = models.CharField(max_length=64)
    author_name = models.CharField(max_length=200)
    is_anonymous_to_peers = models.BooleanField(default=False)
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def visible_author(self, for_lecturer: bool = False) -> str:
        if self.author_role == self.AuthorRole.LECTURER:
            return f"{self.author_name} (Lecturer)"
        if for_lecturer:
            return f"{self.author_name} ({self.author_id})"
        if self.is_anonymous_to_peers:
            return "Anonymous Peer"
        return self.author_name


class CommentUpvote(models.Model):
    comment = models.ForeignKey(
        Comment, on_delete=models.CASCADE, related_name="upvote_records"
    )
    student_id = models.CharField(max_length=32)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["comment", "student_id"],
                name="unique_comment_student_upvote",
            )
        ]


class Poll(models.Model):
    class PresetType(models.TextChoices):
        CUSTOM = "CUSTOM", "Custom Poll"
        UNDERSTANDING = "UNDERSTANDING", "Understanding Check"
        PACE = "PACE", "Pace Check"
        ABCD = "ABCD", "A / B / C / D"
        YESNO = "YESNO", "Yes / No"

    session = models.ForeignKey(
        LectureSession, on_delete=models.CASCADE, related_name="polls"
    )
    question = models.CharField(max_length=300)
    preset_type = models.CharField(
        max_length=24, choices=PresetType.choices, default=PresetType.CUSTOM
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def total_votes(self) -> int:
        return sum(opt.vote_count for opt in self.options.all())

    def __str__(self) -> str:
        return f"Poll ({'ACTIVE' if self.is_active else 'CLOSED'}): {self.question}"


class PollOption(models.Model):
    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name="options")
    label = models.CharField(max_length=160)
    vote_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["id"]

    def percentage(self) -> float:
        total = self.poll.total_votes()
        if total == 0:
            return 0.0
        return round((self.vote_count / total) * 100.0, 1)


class PollVote(models.Model):
    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name="votes")
    option = models.ForeignKey(
        PollOption, on_delete=models.CASCADE, related_name="votes"
    )
    student_id = models.CharField(max_length=32)
    voted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["poll", "student_id"],
                name="unique_poll_student_vote",
            )
        ]


class HomeworkAssignment(models.Model):
    class AnalysisStatus(models.TextChoices):
        NOT_RUN = "NOT_RUN", "Not Run"
        COMPLETED = "COMPLETED", "Completed"
        FAILED = "FAILED", "Failed"

    course = models.ForeignKey(
        Course, on_delete=models.CASCADE, related_name="assignments"
    )
    title = models.CharField(max_length=200)
    prompt = models.TextField(blank=True, default="")
    attachment_name = models.CharField(max_length=255, blank=True, default="")
    attachment_content_type = models.CharField(max_length=128, blank=True, default="")
    attachment_size = models.PositiveIntegerField(default=0)
    attachment_data = models.BinaryField(null=True, blank=True)
    attachment_extracted_text = models.TextField(blank=True, default="")
    due_at = models.DateTimeField(null=True, blank=True)
    analysis_status = models.CharField(
        max_length=16, choices=AnalysisStatus.choices, default=AnalysisStatus.NOT_RUN
    )
    cohort_summary = models.JSONField(null=True, blank=True)
    results_published = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def is_past_due(self) -> bool:
        return bool(self.due_at and timezone.now() > self.due_at)

    @property
    def has_attachment(self) -> bool:
        return bool(self.attachment_name and self.attachment_data)

    @property
    def is_pdf_attachment(self) -> bool:
        return self.attachment_name.lower().endswith(".pdf")

    @property
    def is_slide_attachment(self) -> bool:
        return self.attachment_name.lower().endswith((".ppt", ".pptx"))

    @property
    def is_inline_viewable(self) -> bool:
        return self.attachment_name.lower().endswith((".pdf", ".txt", ".md"))

    @property
    def attachment_size_display(self) -> str:
        size = int(self.attachment_size or 0)
        if size < 1024:
            return f"{size} B"
        if size < 1024 * 1024:
            return f"{round(size / 1024)} KB"
        return f"{size / (1024 * 1024):.1f} MB"

    def __str__(self) -> str:
        return f"{self.course.code}: {self.title}"


class HomeworkSubmission(models.Model):
    class SubmissionType(models.TextChoices):
        GITHUB_URL = "GITHUB_URL", "GitHub Repository URL"
        FILE_OR_TEXT = "FILE_OR_TEXT", "Code / File Upload"

    assignment = models.ForeignKey(
        HomeworkAssignment, on_delete=models.CASCADE, related_name="submissions"
    )
    student_id = models.CharField(max_length=32)
    student_name = models.CharField(max_length=200)
    submission_type = models.CharField(
        max_length=20,
        choices=SubmissionType.choices,
        default=SubmissionType.FILE_OR_TEXT,
    )
    github_url = models.URLField(blank=True, default="")
    code_content = models.TextField(blank=True, default="")
    submitted_at = models.DateTimeField(auto_now=True)

    # Part 6: 0-100 score + focused qualitative paragraph + anonymized peer insight
    score = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    qualitative_feedback = models.TextField(blank=True, default="")
    anonymized_peer_insight = models.TextField(blank=True, default="")
    fetch_error = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["-submitted_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["assignment", "student_id"],
                name="unique_assignment_student_submission",
            )
        ]

    def __str__(self) -> str:
        return f"{self.assignment.title} - {self.student_name} ({self.student_id})"


class LessonMaterial(models.Model):
    session = models.ForeignKey(
        LectureSession, on_delete=models.CASCADE, related_name="materials"
    )
    name = models.CharField(max_length=255)
    content_type = models.CharField(max_length=128)
    size = models.PositiveIntegerField(default=0)
    data = models.BinaryField()
    pages = models.JSONField(default=list)
    page_count = models.PositiveIntegerField(default=0)
    text_length = models.PositiveIntegerField(default=0)
    uploaded_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["uploaded_at", "id"]

    def __str__(self) -> str:
        return f"{self.session_id}: {self.name}"

    @property
    def is_pdf(self) -> bool:
        return self.name.lower().endswith(".pdf")

    @property
    def is_pptx(self) -> bool:
        return self.name.lower().endswith(".pptx")

    def page_label(self, number: int) -> str:
        if self.is_pptx:
            return f"Slide {number}"
        return f"Page {number}"

    @property
    def pages_without_text(self) -> list[int]:
        numbers_with_text = {
            int(page.get("number"))
            for page in (self.pages or [])
            if isinstance(page, dict) and page.get("number") is not None
        }
        return [
            number
            for number in range(1, int(self.page_count or 0) + 1)
            if number not in numbers_with_text
        ]

    @property
    def size_display(self) -> str:
        size = int(self.size or 0)
        if size < 1024:
            return f"{size} B"
        if size < 1024 * 1024:
            return f"{round(size / 1024)} KB"
        return f"{size / (1024 * 1024):.1f} MB"


class TutorConversation(models.Model):
    session = models.ForeignKey(
        LectureSession, on_delete=models.CASCADE, related_name="tutor_conversations"
    )
    student_id = models.CharField(max_length=32)
    browser_key_hash = models.CharField(max_length=64)
    pending_request_id = models.UUIDField(null=True, blank=True)
    pending_since = models.DateTimeField(null=True, blank=True)
    draft_id = models.UUIDField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["session", "student_id", "browser_key_hash"],
                name="unique_tutor_conversation_per_browser",
            )
        ]

    def __str__(self) -> str:
        return f"Tutor chat {self.student_id} in session {self.session_id}"


class TutorMessage(models.Model):
    class Role(models.TextChoices):
        STUDENT = "STUDENT", "Student"
        TUTOR = "TUTOR", "Tutor"

    class Kind(models.TextChoices):
        LESSON = "LESSON", "Lesson"
        NOT_COVERED = "NOT_COVERED", "Not covered"
        CONVERSATION = "CONVERSATION", "Conversation"

    conversation = models.ForeignKey(
        TutorConversation, on_delete=models.CASCADE, related_name="messages"
    )
    role = models.CharField(max_length=8, choices=Role.choices)
    request_id = models.UUIDField()
    body = models.TextField(blank=True, default="")
    kind = models.CharField(
        max_length=16, choices=Kind.choices, blank=True, default=""
    )
    references = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["conversation", "request_id", "role"],
                name="unique_tutor_message_per_request_role",
            )
        ]

    def __str__(self) -> str:
        return f"{self.role}: {self.body[:40]}"


class TutorDailyUsage(models.Model):
    student_id = models.CharField(max_length=32)
    day = models.DateField()
    count = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["student_id", "day"],
                name="unique_tutor_daily_usage",
            )
        ]

    def __str__(self) -> str:
        return f"{self.student_id} {self.day}: {self.count}"


class ConfusionSummary(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        READY = "READY", "Ready"
        NOT_ENOUGH = "NOT_ENOUGH", "Not enough data"
        FAILED = "FAILED", "Failed"

    session = models.ForeignKey(
        LectureSession, on_delete=models.CASCADE, related_name="confusion_summaries"
    )
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.PENDING
    )
    topics = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return f"Confusion summary for session {self.session_id}: {self.status}"
