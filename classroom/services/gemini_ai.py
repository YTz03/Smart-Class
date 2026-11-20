import os
import pathlib
import tempfile
from django.conf import settings
from django.db import transaction
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from classroom.models import HomeworkAssignment, HomeworkSubmission, LectureSession
from classroom.services.errors import (
    BadRequestProblemError,
    GeminiUnavailableError,
    ValidationProblemError,
)
from classroom.services.github_repo import GitHubRepoService

TEXT_SUMMARY_EXTS = {".vtt", ".srt", ".txt"}
MEDIA_SUMMARY_MIME = {
    ".mp4": "video/mp4",
    ".m4a": "audio/mp4",
    ".mp3": "audio/mpeg",
}


class SessionSummaryDraftSchema(BaseModel):
    executive_summary: str = Field(
        description=(
            "A comprehensive 2-3 paragraph (6-10 sentences) academic executive summary "
            "covering: (1) core problem and motivation introduced in the lecture, "
            "(2) technical mechanisms, defaults, and trade-offs (explaining how and why, "
            "not just listing topic names), and (3) student Q&A, pitfalls, and practical takeaways."
        )
    )
    key_concepts: list[str] = Field(
        description=(
            "Key concepts formatted as 'Concept Name — 1-sentence technical explanation from the lecture'."
        )
    )
    topic_timeline: list[str] = Field(
        description=(
            "Chronological segments formatted as 'MM:SS — Segment Title: summary of what was explained'."
        )
    )
    action_items: list[str] = Field(
        description=(
            "Specific homework, labs, readings, tasks, and deadlines mentioned in the lecture."
        )
    )


class StudentSubmissionReviewSchema(BaseModel):
    student_id: str
    score: int = Field(ge=0, le=100)
    qualitative_feedback: str
    anonymized_peer_insight: str


class HomeworkBatchReviewSchema(BaseModel):
    cohort_summary: str
    reviews: list[StudentSubmissionReviewSchema]


class GeminiAIService:
    @staticmethod
    def _get_client() -> genai.Client:
        raw_key = getattr(settings, "GEMINI_API_KEY", None)
        if raw_key is None:
            raw_key = os.environ.get("GEMINI_API_KEY", "")
        api_key = str(raw_key).strip()
        if not api_key:
            raise GeminiUnavailableError(
                "GEMINI_API_KEY is not configured; synthetic AI fallback is disabled."
            )
        return genai.Client(api_key=api_key)

    @classmethod
    def generate_session_summary_draft(
        cls,
        session: LectureSession,
        transcript_text: str = "",
        uploaded_file=None,
    ) -> dict:
        text_payload = str(transcript_text or "").strip()
        media_temp_path: pathlib.Path | None = None
        media_mime: str | None = None

        if uploaded_file is not None:
            fname = getattr(uploaded_file, "name", "")
            ext = pathlib.Path(fname).suffix.lower()
            raw_bytes = uploaded_file.read()
            if not raw_bytes:
                raise ValidationProblemError("Uploaded lecture file is empty.")
            if ext in TEXT_SUMMARY_EXTS:
                decoded = raw_bytes.decode("utf-8-sig", errors="replace").strip()
                text_payload = f"{text_payload}\n{decoded}".strip()
            elif ext in MEDIA_SUMMARY_MIME:
                media_mime = MEDIA_SUMMARY_MIME[ext]
                with tempfile.NamedTemporaryFile(
                    delete=False, suffix=ext, prefix="smartclass_media_"
                ) as tmp:
                    tmp.write(raw_bytes)
                    media_temp_path = pathlib.Path(tmp.name)
            else:
                raise ValidationProblemError(
                    "Unsupported file type. Allowed: .vtt, .srt, .txt, .mp4, .m4a, .mp3."
                )

        if not text_payload and media_temp_path is None:
            if media_temp_path is not None:
                media_temp_path.unlink(missing_ok=True)
            raise ValidationProblemError(
                "Please provide transcript text or upload a .vtt/.srt/.txt/.mp4/.m4a/.mp3 file."
            )

        prompt = (
            f"Analyze lecture '{session.title}' for course '{session.course.title}' "
            "and produce a thorough, student-ready academic lecture summary grounded strictly in the content provided.\n\n"
            "Requirements for each JSON field:\n"
            "1. executive_summary: Write an in-depth, multi-paragraph executive summary (2-3 paragraphs, 6-10 sentences total) "
            "separated by newline breaks. Do NOT write a generic 1-sentence overview listing topics. Synthesize:\n"
            "   - Paragraph 1 (Problem & Context): What problem, motivation, or scenario opened the lecture and why it matters.\n"
            "   - Paragraph 2 (Technical Mechanisms & Trade-offs): Explain the core mechanisms, rules, system defaults, "
            "and engineering trade-offs discussed (the 'how' and 'why', not just terminology).\n"
            "   - Paragraph 3 (Q&A, Pitfalls & Takeaways): Highlight important edge cases, any student questions answered, "
            "common mistakes to avoid, and key practical conclusions.\n"
            "2. key_concepts: List each major concept using the format "
            "'Concept Name — concise 1-sentence technical explanation from the lecture'.\n"
            "3. topic_timeline: List chronological segments using the format "
            "'MM:SS — Segment Title: concrete summary of what was covered'.\n"
            "4. action_items: List every concrete homework task, repository/assignment instruction, reading, quiz prep, "
            "and deadline stated in the lecture.\n\n"
            "Return strictly valid JSON matching this structure:\n"
            '{"executive_summary": "Paragraph 1...\\n\\nParagraph 2...\\n\\nParagraph 3...", '
            '"key_concepts": ["Concept 1 — technical explanation", "Concept 2 — technical explanation"], '
            '"topic_timeline": ["00:00 — Intro: summary", "02:00 — Deep Dive: summary"], '
            '"action_items": ["Concrete task with deadline"]}'
        )

        uploaded_remote = None
        client = None
        try:
            client = cls._get_client()
            contents: list | str
            if media_temp_path is not None:
                uploaded_remote = client.files.upload(
                    file=str(media_temp_path),
                    config=types.UploadFileConfig(mime_type=media_mime),
                )
                contents = (
                    [uploaded_remote, prompt, text_payload]
                    if text_payload
                    else [uploaded_remote, prompt]
                )
            else:
                contents = f"{prompt}\n\nLECTURE CONTENT:\n{text_payload}"

            response = client.models.generate_content(
                model=getattr(settings, "GEMINI_MODEL", "gemini-3.5-flash-lite"),
                contents=contents,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=SessionSummaryDraftSchema,
                ),
            )
            parsed = SessionSummaryDraftSchema.model_validate_json(response.text)
            draft_dict = parsed.model_dump()
        except GeminiUnavailableError:
            raise
        except Exception as exc:
            raise GeminiUnavailableError(
                f"Gemini summary generation failed: {exc}"
            ) from exc
        finally:
            if media_temp_path is not None:
                media_temp_path.unlink(missing_ok=True)
            if client is not None and uploaded_remote is not None:
                try:
                    client.files.delete(name=uploaded_remote.name)
                except Exception:
                    pass

        session.video_summary_draft = draft_dict
        session.summary_status = LectureSession.SummaryStatus.DRAFT
        session.save(update_fields=["video_summary_draft", "summary_status"])
        return draft_dict

    @staticmethod
    def publish_session_summary(
        session: LectureSession, edited_draft: dict | None = None
    ) -> LectureSession:
        payload = edited_draft if edited_draft is not None else session.video_summary_draft
        if not payload:
            raise BadRequestProblemError(
                "No generated summary draft exists to publish."
            )
        try:
            validated = SessionSummaryDraftSchema.model_validate(payload).model_dump()
        except Exception as exc:
            raise ValidationProblemError(
                f"Invalid summary draft structure: {exc}"
            ) from exc

        session.video_summary_draft = validated
        session.video_summary_published = validated
        session.summary_status = LectureSession.SummaryStatus.PUBLISHED
        session.save(
            update_fields=[
                "video_summary_draft",
                "video_summary_published",
                "summary_status",
            ]
        )
        return session

    @staticmethod
    def delete_session_summary(session: LectureSession) -> LectureSession:
        session.video_summary_draft = None
        session.video_summary_published = None
        session.summary_status = LectureSession.SummaryStatus.NONE
        session.save(
            update_fields=[
                "video_summary_draft",
                "video_summary_published",
                "summary_status",
            ]
        )
        return session

    @classmethod
    def run_batch_homework_review(
        cls, assignment: HomeworkAssignment
    ) -> HomeworkAssignment:
        submissions = list(
            assignment.submissions.order_by("student_id")
        )
        if not submissions:
            raise ValidationProblemError(
                "At least one student submission is required before running batch review."
            )

        submission_bundles: list[str] = []
        for sub in submissions:
            sub.fetch_error = ""
            content_for_ai = sub.code_content
            if sub.submission_type == HomeworkSubmission.SubmissionType.GITHUB_URL:
                try:
                    content_for_ai = GitHubRepoService.fetch_public_repo_sources(
                        sub.github_url
                    )
                    sub.code_content = content_for_ai
                except Exception as exc:
                    sub.fetch_error = str(exc)
                    content_for_ai = f"[REPOSITORY FETCH ERROR: {sub.fetch_error}]"
            sub.save(update_fields=["code_content", "fetch_error"])
            submission_bundles.append(
                f"--- STUDENT_ID: {sub.student_id} | NAME: {sub.student_name} | TYPE: {sub.submission_type} ---\n"
                f"{content_for_ai}\n"
            )

        prompt_section = (assignment.prompt or "").strip() or (
            "(See attached assignment document for full instructions and rubric.)"
        )
        attachment_text = (assignment.attachment_extracted_text or "").strip()
        if attachment_text:
            prompt_section = (
                f"{prompt_section}\n\n"
                f"Attached Assignment Document ({assignment.attachment_name}) Text Content:\n"
                f"{attachment_text}"
            )

        batch_prompt = (
            f"You are grading homework assignment '{assignment.title}' for course '{assignment.course.title}'.\n"
            f"Assignment Prompt / Rubric:\n{prompt_section}\n\n"
            "Evaluate ALL cohort submissions comparatively.\n"
            "Rules:\n"
            "1. Assign each student_id an integer score strictly from 0 to 100.\n"
            "2. Write a focused qualitative_feedback paragraph (strengths, gaps, concrete suggestions).\n"
            "3. Write anonymized_peer_insight describing relative class patterns/standing WITHOUT mentioning any classmate names, student IDs, or links.\n"
            "4. If a submission has a REPOSITORY FETCH ERROR, assign score 0 and note the inaccessible repo clearly.\n"
            "5. Return strictly valid JSON matching this exact structure:\n"
            '{"cohort_summary": "overall class performance summary string", '
            '"reviews": [{"student_id": "exact student_id string", "score": 90, '
            '"qualitative_feedback": "feedback paragraph", '
            '"anonymized_peer_insight": "anonymized relative insight"}]}\n\n'
            + "\n".join(submission_bundles)
        )

        pdf_temp_path: pathlib.Path | None = None
        uploaded_pdf = None
        client = None
        try:
            client = cls._get_client()
            contents: list | str = batch_prompt
            if assignment.is_pdf_attachment and assignment.attachment_data:
                pdf_bytes = bytes(assignment.attachment_data)
                if len(pdf_bytes) <= 15 * 1024 * 1024:
                    contents = [
                        types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf"),
                        batch_prompt,
                    ]
                else:
                    with tempfile.NamedTemporaryFile(
                        delete=False, suffix=".pdf", prefix="smartclass_hw_"
                    ) as tmp:
                        tmp.write(pdf_bytes)
                        pdf_temp_path = pathlib.Path(tmp.name)
                    uploaded_pdf = client.files.upload(
                        file=str(pdf_temp_path),
                        config=types.UploadFileConfig(mime_type="application/pdf"),
                    )
                    contents = [uploaded_pdf, batch_prompt]

            response = client.models.generate_content(
                model=getattr(settings, "GEMINI_MODEL", "gemini-3.5-flash-lite"),
                contents=contents,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                ),
            )
            parsed = HomeworkBatchReviewSchema.model_validate_json(response.text)
        except GeminiUnavailableError:
            assignment.analysis_status = HomeworkAssignment.AnalysisStatus.FAILED
            assignment.save(update_fields=["analysis_status"])
            raise
        except Exception as exc:
            assignment.analysis_status = HomeworkAssignment.AnalysisStatus.FAILED
            assignment.save(update_fields=["analysis_status"])
            raise GeminiUnavailableError(
                f"Gemini batch homework review failed: {exc}"
            ) from exc
        finally:
            if pdf_temp_path is not None:
                pdf_temp_path.unlink(missing_ok=True)
            if client is not None and uploaded_pdf is not None:
                try:
                    client.files.delete(name=uploaded_pdf.name)
                except Exception:
                    pass

        review_by_sid = {r.student_id: r for r in parsed.reviews}
        scored_values = [r.score for r in parsed.reviews]
        avg_score = (
            round(sum(scored_values) / len(scored_values), 1)
            if scored_values
            else 0.0
        )

        with transaction.atomic():
            for sub in submissions:
                rev = review_by_sid.get(sub.student_id)
                if rev is not None:
                    sub.score = rev.score
                    sub.qualitative_feedback = rev.qualitative_feedback
                    sub.anonymized_peer_insight = rev.anonymized_peer_insight
                    sub.save(
                        update_fields=[
                            "score",
                            "qualitative_feedback",
                            "anonymized_peer_insight",
                        ]
                    )
            assignment.cohort_summary = {
                "summary": parsed.cohort_summary,
                "average_score": avg_score,
                "evaluated_count": len(parsed.reviews),
            }
            assignment.analysis_status = HomeworkAssignment.AnalysisStatus.COMPLETED
            assignment.results_published = True
            assignment.save(
                update_fields=[
                    "cohort_summary",
                    "analysis_status",
                    "results_published",
                ]
            )
        return assignment
