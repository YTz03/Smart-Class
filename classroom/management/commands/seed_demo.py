import io

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from pptx import Presentation

from classroom.models import (
    Comment,
    CommentReply,
    Course,
    CourseRosterEntry,
    HomeworkAssignment,
    HomeworkSubmission,
    LectureSession,
)
from classroom.services import ClassroomInteractionService, LessonMaterialService

DANA_ID = "318920105"
NOAM_ID = "318920113"
YONATAN_ID = "318920121"
MAYA_ID = "318920139"

# Student IDs used by an older version of this command. They failed the Israeli
# ID checksum, so no real data can use them; rows left by an older run are removed.
OLD_DEMO_IDS = ["318920100", "318920200", "318920300", "318920400"]

QUESTION_BODY = "Why use ONNX Runtime instead of PyTorch inside Cloud Run?"

SAMPLE_FILE_NAME = "oop-basics.pptx"
SAMPLE_SLIDES = [
    (
        "Encapsulation",
        [
            "An object keeps its data together with the methods that work on that data.",
            "Other code uses the public methods and does not change the fields directly.",
            "Example: BankAccount.withdraw() can refuse an amount larger than the balance.",
            "Benefit: the internal representation can change without breaking callers.",
        ],
    ),
    (
        "Inheritance",
        [
            "A subclass reuses and extends the behaviour of a superclass.",
            "It models an is-a relationship: a SavingsAccount is an Account.",
            "A subclass may override a method, but should still honour its contract.",
            "Deep hierarchies are hard to change, because subclasses depend on the parent.",
        ],
    ),
    (
        "Polymorphism",
        [
            "The same call can run different code, depending on the object's actual class.",
            "Example: shape.area() works for both Circle and Rectangle.",
            "Callers depend on the common interface, not on the concrete classes.",
            "A new shape can be added without changing the code that sums the areas.",
        ],
    ),
    (
        "Composition",
        [
            "An object is built from other objects and delegates work to them.",
            "It models a has-a relationship: a Car has an Engine.",
            "Parts can be replaced, even while the program runs, for example in tests.",
            "Common advice: prefer composition over inheritance when reuse is the only goal.",
        ],
    ),
]


def _sample_pptx() -> bytes:
    presentation = Presentation()
    for title, bullets in SAMPLE_SLIDES:
        slide = presentation.slides.add_slide(presentation.slide_layouts[1])
        slide.shapes.title.text = title
        slide.placeholders[1].text = "\n".join(bullets)
    buffer = io.BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()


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

        CourseRosterEntry.objects.filter(course=course, student_id__in=OLD_DEMO_IDS).delete()
        roster_seed = [
            (DANA_ID, "Dana Levi"),
            (NOAM_ID, "Noam Cohen"),
            (YONATAN_ID, "יונתן צפניה"),
            (MAYA_ID, "Maya Mizrahi"),
        ]
        for sid, name in roster_seed:
            CourseRosterEntry.objects.get_or_create(
                course=course,
                student_id=sid,
                defaults={"full_name": name},
            )

        session, _ = LectureSession.objects.get_or_create(
            session_code="DEMO26",
            defaults={
                "course": course,
                "title": "Lecture 05 — OOP Architecture & Live Demo",
                "late_cutoff_minutes": 15,
            },
        )

        # Checked one by one (not only on creation) so a database left half-seeded
        # by an older failed run gets the missing pieces on the next run.
        if not Comment.objects.filter(session=session, body=QUESTION_BODY).exists():
            q = ClassroomInteractionService.post_comment(
                session=session,
                student_id=DANA_ID,
                student_name="Dana Levi",
                category=Comment.Category.QUESTION,
                body=QUESTION_BODY,
                is_anonymous_to_peers=True,
            )
            ClassroomInteractionService.post_reply(
                comment=q,
                author_role=CommentReply.AuthorRole.LECTURER,
                author_id=str(lecturer.id),
                author_name="Lecturer",
                body="ONNX Runtime removes ~2 GB of PyTorch overhead while running CPU inference in ~50 ms.",
            )

        if not session.materials.exists():
            LessonMaterialService.add(
                session, ContentFile(_sample_pptx(), name=SAMPLE_FILE_NAME)
            )

        if not session.polls.exists():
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
        HomeworkSubmission.objects.filter(assignment=hw, student_id__in=OLD_DEMO_IDS).delete()
        HomeworkSubmission.objects.get_or_create(
            assignment=hw,
            student_id=DANA_ID,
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
