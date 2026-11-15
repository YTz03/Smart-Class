from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from classroom.models import (
    Comment,
    CommentReply,
    Course,
    CourseRosterEntry,
    HomeworkAssignment,
    HomeworkSubmission,
    LectureSession,
)
from classroom.services import ClassroomInteractionService


class Command(BaseCommand):
    help = "Seed demo lecturer, course roster, active lecture session, poll, Q&A, and homework assignment."

    def handle(self, *args, **options):
        User = get_user_model()
        lecturer, _ = User.objects.get_or_create(
            username="lecturer",
            defaults={"email": "lecturer@smartclass.edu", "first_name": "Boaz", "last_name": "Ben-Moshe"},
        )
        lecturer.set_password("smartclass2026")
        lecturer.save()

        course, _ = Course.objects.get_or_create(
            lecturer=lecturer,
            code="CS101",
            semester="2026-A",
            defaults={"title": "Introduction to Software Engineering (OOP/OOD)"},
        )

        roster_seed = [
            ("318920100", "Dana Levi"),
            ("318920200", "Noam Cohen"),
            ("318920300", "יונתן צפניה"),
            ("318920400", "Maya Mizrahi"),
        ]
        for sid, name in roster_seed:
            CourseRosterEntry.objects.get_or_create(
                course=course,
                student_id=sid,
                defaults={"full_name": name},
            )

        session, created = LectureSession.objects.get_or_create(
            session_code="DEMO26",
            defaults={
                "course": course,
                "title": "Lecture 05 — OOP Architecture & Live Demo",
                "late_cutoff_minutes": 15,
            },
        )
        if created:
            q = ClassroomInteractionService.post_comment(
                session=session,
                student_id="318920100",
                student_name="Dana Levi",
                category=Comment.Category.QUESTION,
                body="Why use ONNX Runtime instead of PyTorch inside Cloud Run?",
                is_anonymous_to_peers=True,
            )
            ClassroomInteractionService.post_reply(
                comment=q,
                author_role=CommentReply.AuthorRole.LECTURER,
                author_id=str(lecturer.id),
                author_name="Lecturer",
                body="ONNX Runtime removes ~2 GB of PyTorch overhead while running CPU inference in ~50 ms.",
            )
            ClassroomInteractionService.launch_poll(
                session=session,
                preset_type="UNDERSTANDING",
            )

        hw, _ = HomeworkAssignment.objects.get_or_create(
            course=course,
            title="Ex2 — Smart Class OOD Mini-Service",
            defaults={
                "prompt": "Submit a public GitHub repo URL or Python module showing clean separation between HTTP controllers and domain services."
            },
        )
        HomeworkSubmission.objects.get_or_create(
            assignment=hw,
            student_id="318920100",
            defaults={
                "student_name": "Dana Levi",
                "submission_type": HomeworkSubmission.SubmissionType.FILE_OR_TEXT,
                "code_content": "class TokenService:\n    def issue(self, code): return f'{code}:ok'\n",
            },
        )

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded demo data: lecturer='lecturer' (pass 'smartclass2026'), session='{session.session_code}', hw_id={hw.id}"
            )
        )
