import os
import pathlib
import tempfile
import time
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


class TeachingQualityReviewSchema(BaseModel):
    overall_assessment: str = Field(
        description=(
            "2-4 sentence candid, balanced pedagogical review of the lecture's delivery, "
            "clarity, pacing, structure, and student engagement."
        )
    )
    what_went_well: list[str] = Field(
        description=(
            "2-4 specific pedagogical strengths observed in the lecture, referencing concrete "
            "moments, explanations, or Q&A handling."
        )
    )
    areas_for_improvement: list[str] = Field(
        description=(
            "2-4 honest, specific weaknesses or gaps in delivery (e.g. rushed segments, "
            "missing examples, abrupt transitions, unclear definitions, or lack of checks for understanding)."
        )
    )
    actionable_recommendations: list[str] = Field(
        description=(
            "2-4 concrete, practical steps the lecturer can take in the next lecture to address those gaps."
        )
    )


class SessionSummaryWithReviewSchema(SessionSummaryDraftSchema):
    teaching_review: TeachingQualityReviewSchema


class StudentSubmissionReviewSchema(BaseModel):
    student_id: str = Field(description="Exact student_id string from the input.")
    score: int = Field(
        ge=0,
        le=100,
        description="Accurate integer grade from 0 to 100 based strictly on the rubric and submitted code/answers.",
    )
    qualitative_feedback: str = Field(
        description=(
            "Specific per-question/rubric evaluation citing what this student implemented correctly "
            "and what mistakes/bugs exist in their submission. If a mistake they made was also made "
            "by many/most students in the class, explicitly state that more/most students in the class "
            "made the same mistake on that question."
        )
    )
    anonymized_peer_insight: str = Field(
        description=(
            "Comparative class insight comparing this student's work to the whole class level: "
            "explicitly note which questions/mistakes were shared by most or more students in the class "
            "(e.g., 'Most students in the class made the same mistake on Question X...') and how this "
            "submission compares overall, with ZERO classmate names, student IDs, or links."
        )
    )


class HomeworkBatchReviewSchema(BaseModel):
    cohort_summary: str = Field(
        description=(
            "Overall class cohort summary noting class performance per question/topic and "
            "highlighting specific questions or edge cases that most students got wrong."
        )
    )
    reviews: list[StudentSubmissionReviewSchema]


class GeminiAIService:
    FALLBACK_MODELS = (
        "gemini-3.5-flash",
        "gemini-3.1-flash-lite",
    )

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
    def _generate_content_with_fallback(cls, client, contents, config):
        primary = str(
            getattr(settings, "GEMINI_MODEL", "gemini-3.5-flash-lite")
            or "gemini-3.5-flash-lite"
        ).strip()
        candidates = list(dict.fromkeys([primary, *cls.FALLBACK_MODELS]))
        last_exc: Exception | None = None
        for idx, model in enumerate(candidates):
            for attempt in range(2):
                try:
                    return client.models.generate_content(
                        model=model,
                        contents=contents,
                        config=config,
                    )
                except Exception as exc:
                    last_exc = exc
                    msg = str(exc).lower()
                    is_busy = (
                        "503" in msg
                        or "unavailable" in msg
                        or "high demand" in msg
                        or "429" in msg
                    )
                    is_missing_model = "404" in msg or "not_found" in msg
                    if is_busy and attempt == 0:
                        time.sleep(1.5)
                        continue
                    if (is_busy or is_missing_model) and idx < len(candidates) - 1:
                        break
                    raise
        raise last_exc  # type: ignore[misc]

    @classmethod
    def generate_session_summary_draft(
        cls,
        session: LectureSession,
        transcript_text: str = "",
        uploaded_file=None,
        language: str = "en",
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

        lang_code = "he" if str(language or "").strip().lower().startswith("he") else "en"
        lang_instruction = (
            "IMPORTANT: Write ALL output text in natural, clear Hebrew (עברית), "
            "keeping JSON keys in English and standard technical terms in English where appropriate.\n\n"
            if lang_code == "he"
            else "IMPORTANT: Write ALL output text in natural, clear English.\n\n"
        )

        prompt = (
            f"Analyze lecture '{session.title}' for course '{session.course.title}' "
            "and produce a thorough, student-ready academic lecture summary grounded strictly in the content provided.\n\n"
            f"{lang_instruction}"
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
            "3. topic_timeline: Cover the ENTIRE lecture from start to finish (00:00:00 through the very end of the recording/transcript — "
            "do NOT stop early or omit the second half). Use chronological segments with format "
            "'HH:MM:SS — Segment Title: concrete summary of what was covered' (or 'MM:SS' if under 1 hour), "
            "making sure the final segment reflects the end of the lecture.\n"
            "4. action_items: List every concrete homework task, repository/assignment instruction, reading, quiz prep, "
            "and deadline stated in the lecture.\n"
            "5. teaching_review (PRIVATE FOR LECTURER ONLY — NEVER SHOWN TO STUDENTS): Provide an honest, constructive "
            "pedagogical evaluation of the lecture delivery grounded strictly in the provided lecture content/recording:\n"
            "   - overall_assessment: 2-4 sentences assessing clarity, pacing, structure, and engagement.\n"
            "   - what_went_well: 2-4 specific strengths referencing concrete topics, examples, or Q&A moments.\n"
            "   - areas_for_improvement: 2-4 specific things that were not so good or could be clearer "
            "(e.g., rushed transitions, missing examples, unexplained assumptions, or limited checks for understanding).\n"
            "   - actionable_recommendations: 2-4 concrete, practical improvements for the next lecture.\n\n"
            "Return strictly valid JSON matching this structure:\n"
            '{"executive_summary": "Paragraph 1...\\n\\nParagraph 2...\\n\\nParagraph 3...", '
            '"key_concepts": ["Concept 1 — technical explanation", "Concept 2 — technical explanation"], '
            '"topic_timeline": ["00:00:00 — Intro: summary", "00:30:00 — Core Topic: summary", "01:15:00 — Wrap-up: summary"], '
            '"action_items": ["Concrete task with deadline"], '
            '"teaching_review": {"overall_assessment": "...", "what_went_well": ["..."], '
            '"areas_for_improvement": ["..."], "actionable_recommendations": ["..."]}}'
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

            response = cls._generate_content_with_fallback(
                client=client,
                contents=contents,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=SessionSummaryWithReviewSchema,
                ),
            )
            parsed = SessionSummaryWithReviewSchema.model_validate_json(response.text)
            draft_dict = SessionSummaryDraftSchema.model_validate(
                parsed.model_dump()
            ).model_dump()
            teaching_review_dict = parsed.teaching_review.model_dump()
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
        session.teaching_review = teaching_review_dict
        session.summary_status = LectureSession.SummaryStatus.DRAFT
        session.save(
            update_fields=["video_summary_draft", "teaching_review", "summary_status"]
        )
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
        session.teaching_review = None
        session.summary_status = LectureSession.SummaryStatus.NONE
        session.save(
            update_fields=[
                "video_summary_draft",
                "video_summary_published",
                "teaching_review",
                "summary_status",
            ]
        )
        return session

    @classmethod
    def run_batch_homework_review(
        cls, assignment: HomeworkAssignment, language: str = "en"
    ) -> HomeworkAssignment:
        submissions = list(
            assignment.submissions.order_by("student_id")
        )
        if not submissions:
            raise ValidationProblemError(
                "At least one student submission is required before running batch review."
            )

        submission_bundles: list[str] = []
        multimodal_parts: list = []
        for sub in submissions:
            sub.fetch_error = "" if not (sub.fetch_error or "").startswith("UNMATCHED:") else sub.fetch_error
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
            if content_for_ai.startswith("[[SC_BINARY:"):
                import base64 as _b64
                try:
                    header, b64_data = content_for_ai.split("]]", 1)
                    _, mime, fname = header[2:].split(":", 2)
                    raw_bytes = _b64.b64decode(b64_data)
                    multimodal_parts.append(
                        f"--- ATTACHED SUBMISSION FILE FOR STUDENT_ID: {sub.student_id} | NAME: {sub.student_name} | FILE: {fname} ---"
                    )
                    multimodal_parts.append(
                        types.Part.from_bytes(data=raw_bytes, mime_type=mime)
                    )
                    content_for_ai = f"[See attached {mime} file '{fname}' below. Student name or ID may appear inside the PDF/image.]"
                except Exception as exc:
                    content_for_ai = f"[FILE DECODE ERROR: {exc}]"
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

        lang_code = "he" if str(language or "").strip().lower().startswith("he") else "en"
        lang_instruction = (
            "IMPORTANT: Write ALL output text (cohort_summary, qualitative_feedback, anonymized_peer_insight) "
            "in natural, clear Hebrew (עברית), keeping JSON keys in English and standard math/code terms in English where appropriate.\n"
            if lang_code == "he"
            else "IMPORTANT: Write ALL output text (cohort_summary, qualitative_feedback, anonymized_peer_insight) in natural, clear English.\n"
        )

        batch_prompt = (
            f"You are grading homework assignment '{assignment.title}' for course '{assignment.course.title}'.\n"
            f"{lang_instruction}"
            f"Assignment Prompt / Rubric:\n{prompt_section}\n\n"
            "Carefully inspect every student's submitted work requirement-by-requirement against the rubric/assignment instructions, "
            "and compare ALL submissions across the entire class cohort.\n"
            "Rules:\n"
            "1. If the lecturer provided only the student-facing assignment instructions/PDF without explicit point weights or grading instructions, "
            "FIRST derive a clear, structured 100-point grading rubric from the assignment's stated problem definition, algorithm steps, edge cases, "
            "performance/design requirements, and To-Do deliverables, and apply that exact same rubric to grade every student.\n"
            "2. Grade strictly and consistently against what each student actually submitted: assign each student_id "
            "an integer score from 0 to 100. Award consistent partial credit across students—if two students have the same "
            "functional implementation and make the same mistake/omission on a part, they MUST receive the exact same points on that part.\n"
            "3. Count across all submitted students how many students actually made each mistake:\n"
            "   - ONLY state that more/most students in the class made the same mistake when 2 or more submissions in this batch actually made that mistake.\n"
            "   - If a student made a mistake on a part that the other student(s) solved correctly, clearly state it as an individual mistake/gap rather than claiming classmates made it.\n"
            "4. Write a detailed qualitative_feedback paragraph referencing each rubric criterion/question and what the student got right or wrong, "
            "explicitly noting any mistake they made that most/more students in the class also made. Distinguish root mistakes from cascading carry-through errors across parts of a question and award partial credit for correct method on subsequent parts.\n"
            "5. Write anonymized_peer_insight comparing this student accurately to the actual class average (explicitly state whether "
            "their score is above, around, or below the batch average) and calling out shared class-wide mistakes vs. individual strengths/gaps, "
            "with ZERO classmate names, student IDs, or repository URLs.\n"
            "6. Summarize overall class performance and common shared mistakes per part in cohort_summary. "
            "Do NOT calculate or state a numeric class average in cohort_summary (the app computes and displays the exact average_score separately).\n"
            "7. If a submission has a REPOSITORY FETCH ERROR, assign score 0 and note the inaccessible repo clearly.\n"
            "8. If two or more submissions appear identical or very closely copied, DO NOT dismiss or zero them out—grade them normally and add a brief note "
            "in cohort_summary and their qualitative_feedback that they share identical/similar work (as this may be permitted group homework).\n"
            "9. Return strictly valid JSON matching this exact structure:\n"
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
            if multimodal_parts:
                contents = (contents if isinstance(contents, list) else [contents]) + multimodal_parts

            response = cls._generate_content_with_fallback(
                client=client,
                contents=contents,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=HomeworkBatchReviewSchema,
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
            assignment.results_published = False
            assignment.save(
                update_fields=[
                    "cohort_summary",
                    "analysis_status",
                    "results_published",
                ]
            )
        return assignment
