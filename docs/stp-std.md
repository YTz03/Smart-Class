# Smart Class — Software Test Plan & Test Descriptions (STP / STD)

**Project:** Smart Class — Web-Based Classroom Engagement & AI Assessment Tool
**Course:** Introduction to Software Engineering (OOP/OOD), Ariel University
**Standard Alignment:** IEEE 829 / Lecture 02a & Lecture 03a (Class-Mapped Testing & RTM)
**Document Role:** Assignment Ex2 To-Do #9 (*Testing Strategy Addressing Every Domain & Service Class*)

---

## 1. Software Test Plan (STP)

### 1.1 Test Scope & Execution Environment
All tests execute strictly inside the **Docker Compose (`python:3.12-slim` + `postgres:16`)** environment so database constraints, `F()` SQL atomicity, bilingual UTF-8 encoding, and OpenCV/ONNX runtime dependencies are verified under production-identical conditions. Local host `.venv` and SQLite are never used. **Current status (as of 2026-12-31):** the full suite (`docker compose exec -T web python -m pytest -q`) has 261 passing tests and 5 skipped ones, the opt-in live-Gemini tests, which run only with `RUN_LIVE_GEMINI=1` and a `GEMINI_API_KEY`. The three live tests for lecture summaries and homework grading were verified against the real API (see `tools.md`); the two tutor tests were run against the real API on 2026-12-31 and passed (`specs/001-ai-tutor/evaluation.md`).

### 1.2 Test Levels & Strategy
1. **Unit & Service Tests:** Target individual domain models and pure services (`RosterService`, `AttendanceTokenService`, `PhotoHeadcountService`, `SpreadsheetExportService`, `GitHubRepoService`).
2. **PostgreSQL Integration & API Contract Tests:** Exercise Django controllers against real `postgres:16` transactions, verifying HTTP status codes, signed device cookies, ownership permissions, and RFC 9457 `application/problem+json` error payloads.
3. **Concurrency / Race Tests:** Multi-threaded `ThreadPoolExecutor` bursts verifying `UniqueConstraint` and `F()` atomic updates across simultaneous check-ins, votes, and upvotes.
4. **External Dependency Isolation vs. Live Smoke:**
   - CI suite mocks external HTTP responses from `google-genai` and GitHub REST API while testing retry/error handling (`503` on Gemini failure — **no mock fallback generator**).
   - Pre-demo manual/live smoke checks verify real `GEMINI_API_KEY` media summarization, GitHub batch `0–100` grading, and CPU `YOLOv8n`/`YOLO11n` ONNX counting against real classroom photos.
5. **AI Tutor Tests:**
   - **Fake Gemini:** the client is replaced by a mock (`fake_gemini` fixture in `classroom/conftest.py`), so prompts, reply checking, limits and failures are tested without network calls. The closing summary thread is replaced by default and run by the test.
   - **Opt-in live tests:** one for tutor answers (covered and not covered) and one for a shared-confusion summary.
   - **Transaction and thread tests:** `django_db(transaction=True)` tests with real threads on PostgreSQL cover simultaneous messages, approvals, uploads and closings, and closing while an answer is prepared.
   - **Load test:** `scripts/tutor_load_test.py` starts the real server with a fake AI that waits 10 seconds, lets 30 students ask the tutor at once and times check-ins, votes and polls (limit 2 seconds), then repeats without the tutor as a baseline. It runs only against an empty, throwaway database (commands in the script). Result on 2026-12-31: check-in and polls under 0.1 s and 30 of 30 students answered, in 3 of 3 runs (`specs/001-ai-tutor/evaluation.md`).
   - **Manual checks:** the table in `specs/001-ai-tutor/quickstart.md`, at phone and desktop size, in Hebrew and English (done on 2026-12-31 with demo files, uploads only at desktop size; see `evaluation.md`).

---

## 2. Software Test Descriptions (STD — Class-Mapped)

### 2.1 Foundation, Auth & Roster Classes (`Course`, `CourseRosterEntry`, `RosterService`)

#### `TC-CORE-01`: Multi-Teacher Authentication & Tenant Ownership Isolation
- **Target Classes:** `LecturerUser`, `Course`, `LectureSession`, View Permissions
- **Verifies:** `REQ-CORE-01`, `UC-01`
- **Steps:** Authenticate Lecturer A and create `Course("CS101")`. Authenticate Lecturer B and request Lecturer A's roster import, export, moderation, or batch grading endpoints.
- **Expected Result:** Lecturer A succeeds (`200`/`201`); Lecturer B receives `403 Forbidden` (RFC 9457) across all protected lecturer actions.

#### `TC-CORE-02`: Course Roster CSV & XLSX Ingestion and ID Normalization
- **Target Classes:** `RosterService.import_roster_file()`, `RosterService.upsert_entry()`, `CourseRosterEntry`
- **Verifies:** `REQ-CORE-02`, `REQ-NFR-02`, `UC-01`
- **Steps:** Upload a UTF-8-BOM CSV and an `.xlsx` file containing `Student ID` and bilingual Hebrew/English `Full Name` columns, followed by a malformed CSV missing `Full Name`.
- **Expected Result:** Valid uploads upsert `CourseRosterEntry` rows cleanly with intact Hebrew characters; malformed CSV fails with RFC 9457 `400 Bad Request` detailing the missing column.

#### `TC-CORE-03`: Zero-Password Student Identity Enforcement (`Student ID` + `Full Name`)
- **Target Classes:** `AttendanceRegistrationService`, `ClassroomInteractionService`, `HomeworkSubmission`
- **Verifies:** `REQ-CORE-03`, `UC-02`, `UC-04`, `UC-05`, `UC-07`
- **Steps:** Check in without a name; post a comment and a homework submission without an identity cookie; submit homework with a cookie but no name; check in with both fields and no password. Send another student's ID in requests to Q&A, poll, homework and student pages.
- **Expected Result:** Missing name fails with `422`; requests without a signed identity cookie fail with `403`; a valid check-in succeeds without a password; an ID sent in the request is ignored in favour of the cookie.
- **Tests:** `test_tc_core_03_student_id_and_name_required`, `test_identity_request_id_ignored_in_comment_reply_and_upvote`, `test_identity_request_id_ignored_in_poll_vote_and_live_state`, `test_identity_request_id_ignored_in_homework_review_submit_and_delete`, `test_identity_request_id_ignored_on_student_pages_and_attachment`, `test_tc_sec_cookie_identify_sets_secure_student_cookie`

---

### 2.2 Attendance & Photo Headcount Classes (`AttendanceTokenService`, `AttendanceRegistrationService`, `PhotoHeadcountService`)

#### `TC-ATT-01`: Rolling 15s HMAC Token, Corner 4-Digit PIN & 1-Bucket Grace Window
- **Target Classes & Methods:** `AttendanceTokenService.generate_token_and_pin()`, `verify_token_or_pin()`, `build_qr_svg()`
- **Verifies:** `REQ-ATT-01`, `UC-02`
- **Steps:**
  1. Generate token & 4-digit PIN at $T = 1500\text{ s}$ (bucket `100`) and render inline SVG QR.
  2. Verify at $T = 1505\text{ s}$ (same bucket), $T = 1520\text{ s}$ (bucket `101`, inside `30s` total grace window), and $T = 1535\text{ s}$ (bucket `102`, expired).
  3. Verify the first-time-student rule: at $T = 1535\text{ s}$ the QR token validates with `extra_qr_grace=True` (`45s` total) while $T = 1550\text{ s}$ (bucket `103`) is still expired; then run the end-to-end flow `GET /attend/<code>/?t=<token>` (sets `smartclass_first_qr`) → `POST /identify/` → `POST /checkin/` at bucket `102` with `first_time_login=true`.
- **Expected Result:** SVG contains valid `<svg` XML referencing `/attend/<code>/?t=`; steps at `1505s` and `1520s` validate (`QR_SCAN` / `MANUAL_PIN`); step at `1535s` rejects with `401 Unauthorized` for a returning student (and for the PIN); the first-time QR flow at `1535s` succeeds with `201 Created` (`check_in_method = QR_SCAN`) and `1550s` still fails.

#### `TC-ATT-02`: Roster Matching by `Student ID` & `Pending (Not on Roster)` Queue
- **Target Classes & Methods:** `RosterService.find_by_student_id()`, `AttendanceRegistrationService.register_check_in()`, `moderate_pending()`
- **Verifies:** `REQ-ATT-02`, `UC-02`
- **Steps:**
  1. Check in student `"111222333"` (present on `CourseRosterEntry` even with minor name punctuation difference).
  2. Check in student `"999888777"` `"Dana Cohen"` (not on roster).
  3. Lecturer calls `moderate_pending(record, approve=True, add_to_roster=True)` and for another pending record `approve=False`.
- **Expected Result:** `"111222333"` auto-marks `approval_status="APPROVED"` (`not_on_roster=False`); `"999888777"` persists with `approval_status="PENDING"` (`not_on_roster=True`); approving promotes status to `APPROVED` and inserts `"999888777"` into `CourseRosterEntry`; rejecting sets `REJECTED`.

#### `TC-ATT-03`: Signed Device-Lock Cookie & Duplicate Check-In Concurrency Race
- **Target Classes & Methods:** `AttendanceRegistrationService.register_check_in()`, `AttendanceRecord` (`UniqueConstraint`)
- **Verifies:** `REQ-ATT-03`, `REQ-NFR-01`, `UC-02`
- **Steps:**
  1. Student A checks in cleanly (`201 Created`) and receives signed device cookie. Re-using the same browser cookie for Student B is attempted.
  2. Launch 20 parallel check-in threads (`ThreadPoolExecutor`) with identical `(session, student_id)`.
- **Expected Result:** Same-cookie second student fails with `409 Conflict` (`DEVICE_LOCKED`); parallel duplicate race commits strictly `1` `AttendanceRecord` row and rejects remaining threads with `409 Conflict`.

#### `TC-ATT-04`: Late-Arrival Cutoff & Manual Lecturer Status Toggles
- **Target Classes & Methods:** `LectureSession.late_cutoff_minutes`, `AttendanceRegistrationService.register_check_in()`, `set_manual_status()`
- **Verifies:** `REQ-ATT-04`, `UC-02`, `UC-03`
- **Steps:** Check in Student A at `+5 min` (`cutoff=15`) and Student B at `+20 min` before session closure; lecturer manually toggles Student C from `ABSENT` to `PRESENT`.
- **Expected Result:** Student A records `PRESENT`, Student B records `LATE`, Student C updates to `PRESENT` with `check_in_method="LECTURER_MANUAL"`.

#### `TC-ATT-05`: Local Photo Headcount (OpenCV + YOLO ONNX), Gap Calculation & Zero Image Retention
- **Target Classes & Methods:** `PhotoHeadcountService.count_students_from_bytes()`, `adjust_headcount()`, `LectureSession.qr_vs_photo_gap()`
- **Verifies:** `REQ-ATT-05`, `REQ-NFR-04`, `UC-02`
- **Steps:** Upload valid classroom JPEG containing visible people; record detected integer headcount; apply manual adjustment (`photo_headcount_adjusted`); upload corrupt non-image bytes; inspect container filesystem/DB fields.
- **Expected Result:** Returns integer count (`> 0`), computes `qr_vs_photo_gap`, preserves zero image files or image blobs in PostgreSQL/disk, updates manual adjustment, and returns `422 Unprocessable Entity` on invalid image bytes.

---

### 2.3 Online & Exportable Spreadsheet Classes (`SpreadsheetExportService`)

#### `TC-XLS-01`: Online Table Search, Status Filter & Inline Action Responses
- **Target Classes & Methods:** `AttendanceController`, `AttendanceRegistrationService`
- **Verifies:** `REQ-XLS-01`, `UC-03`
- **Steps:** Seed `PRESENT`, `LATE`, `ABSENT`, `PENDING (Not on Roster)`, and `REJECTED` records; query filter endpoints (`status=not_on_roster`, query string search by Hebrew name) and trigger inline Approve + Toggle Present.
- **Expected Result:** Filtered subset accurately matches query; inline actions persist cleanly and update live counts.

#### `TC-XLS-02`: Dual-Scope UTF-8-BOM CSV & `.xlsx` Export (Per-Lecture & Full-Course Matrix)
- **Target Classes & Methods:** `SpreadsheetExportService.export_session_csv/xlsx()`, `export_course_matrix_csv/xlsx()`
- **Verifies:** `REQ-XLS-02`, `REQ-NFR-02`, `UC-03`
- **Steps:** Seed 2 closed sessions across enrolled roster students (including Hebrew names); request both per-session and course-matrix CSV and `.xlsx` endpoints.
- **Expected Result:** CSV starts with UTF-8 BOM `\ufeff`; `.xlsx` parses via `openpyxl.load_workbook()`; course matrix lists each lecture column and accurate attendance `%` per student.

#### `TC-XLS-03`: Export Inclusion/Exclusion Rules & Summary Gap Block
- **Target Classes & Methods:** `SpreadsheetExportService`
- **Verifies:** `REQ-XLS-03`, `UC-03`
- **Steps:** Include `APPROVED`, `PENDING (Not on Roster)`, and `REJECTED` records in a session with `photo_headcount = 24`; export `.xlsx` and inspect all worksheets/cells.
- **Expected Result:** `APPROVED` rows appear; `PENDING` rows appear with an explicit `Pending Approval (Not on Roster)` marker; `REJECTED` rows are absent; Summary block shows Date, Title, Total Enrolled, Present/Late/Absent counts, Photo Headcount (`24`), and QR vs. Photo Match Gap.

---

### 2.4 Live/Offline Q&A & Survey Poll Classes (`Comment`, `CommentReply`, `Poll`, `PollVote`, `ClassroomInteractionService`)

#### `TC-QA-01`: Tagged Comments (`Question`/`Suggestion`) & Peer Anonymity Projection
- **Target Classes & Methods:** `Comment.visible_author()`, `ClassroomInteractionService.post_comment()`
- **Verifies:** `REQ-QA-01`, `UC-04`
- **Steps:** Submit a `QUESTION` with `is_anonymous_to_peers=True` and a `SUGGESTION` with `is_anonymous_to_peers=False`. Fetch student Q&A payload vs. lecturer Q&A payload.
- **Expected Result:** Student payload replaces anonymous author's identity with `"Anonymous Peer"` (never exposing `student_id`/`student_name`); lecturer payload always returns real `student_id` and `student_name`.

#### `TC-QA-02`: 1-Level Replies, Lecturer Resolution, Pinning & Concurrent Upvotes
- **Target Classes & Methods:** `CommentReply`, `ClassroomInteractionService.post_reply()`, `upvote_comment()`, `toggle_resolve()`
- **Verifies:** `REQ-QA-02`, `REQ-QA-04`, `REQ-NFR-01`, `UC-04`
- **Steps:** Post peer and lecturer 1-level replies; click *"Mark as Answer / Resolved"* and Pin; fire 25 concurrent upvote requests via `ThreadPoolExecutor`; fetch live-state and the projector page after a non-anonymous comment with a reply.
- **Expected Result:** Replies link cleanly under parent `Comment`; `is_resolved` and `is_pinned` update; `upvotes == 25` with zero lost increments; comments and replies expose `public_author_display` (real name when non-anonymous) and the projector page renders them.

#### `TC-QA-03`: Seamless `LIVE` -> `OFFLINE` Continuity After Session Closure
- **Target Classes & Methods:** `LectureSession.status`, `ClassroomInteractionService.post_comment()`
- **Verifies:** `REQ-QA-03`, `UC-04`
- **Steps:** Post comment while session is `ACTIVE` (`LIVE` badge), close session, then post another comment and reply while `CLOSED`.
- **Expected Result:** Both live and closed-session submissions succeed (`201 Created`); UI/JSON state reflects `LIVE` while active and `OFFLINE` once closed.

#### `TC-POLL-01`: Preset Templates & Custom Survey-Only Polls (2–5 Options)
- **Target Classes & Methods:** `Poll`, `PollOption`, `ClassroomInteractionService.launch_poll()`
- **Verifies:** `REQ-POLL-01`, `UC-05`
- **Steps:** Launch `UNDERSTANDING` preset poll and then launch a custom poll with 3 options (attempting invalid 1-option and 6-option payloads).
- **Expected Result:** Preset and 3-option polls create `Poll` + `PollOption` rows cleanly (no quiz-correct field); `< 2` or `> 5` options fail with `422 Unprocessable Entity`.

#### `TC-POLL-02`: Single Active Poll Invariant & Session Poll History
- **Target Classes & Methods:** `ClassroomInteractionService.launch_poll()`, `Poll`
- **Verifies:** `REQ-POLL-02`, `UC-05`
- **Steps:** Launch Poll 1, cast votes, then launch Poll 2 in the same session.
- **Expected Result:** Launching Poll 2 atomically sets Poll 1 `is_active = False` (`closed_at` set) and preserves Poll 1 under Session Poll History while Poll 2 becomes the sole active poll.

#### `TC-POLL-03`: Blind Pre-Vote Visibility & Concurrent Single-Vote Enforcement
- **Target Classes & Methods:** `ClassroomInteractionService.cast_vote()`, `PollVote` (`UniqueConstraint`)
- **Verifies:** `REQ-POLL-03`, `REQ-NFR-01`, `UC-05`
- **Steps:** Query live-state before Student A votes; cast vote; attempt duplicate concurrent votes for Student A; query live-state post-vote.
- **Expected Result:** Pre-vote student JSON hides counts/percentages; first vote commits (`201 Created`) and unlocks percentages; duplicate vote triggers `409 Conflict` with `vote_count` strictly incremented once.

---

### 2.5 Gemini AI Classes (`GitHubRepoService`, `GeminiAIService`, `HomeworkAssignment`, `HomeworkSubmission`)

#### `TC-AI-SUM-01` & `TC-AI-SUM-02`: Gemini-Only Multi-Format Summary Generation, Temp Media Purge & 503 Failure Handling
- **Target Classes & Methods:** `GeminiAIService.generate_session_summary_draft()`, `LectureSession`
- **Verifies:** `REQ-AI-SUM-01`, `REQ-AI-SUM-02`, `REQ-NFR-04`, `UC-06`
- **Steps:**
  1. Submit `.vtt` transcript text and `.mp4` sample upload (mocking `google-genai` SDK success) -> verify 4-part structured JSON (`executive_summary`, `key_concepts`, `topic_timeline`, `action_items`) and verify uploaded temp video file is deleted after processing.
  2. Simulate Gemini API timeout/503 error.
- **Expected Result:** Success persists structured 4-part JSON and removes temporary media file; Gemini outage raises `GeminiUnavailableError` -> returns RFC 9457 `503 Service Unavailable` (explicitly verifying **zero mock fallback** text is generated).

#### `TC-AI-SUM-03`: Summary Draft & Publish Visibility Gate
- **Target Classes & Methods:** `GeminiAIService.publish_session_summary()`, `LectureSession.summary_status`
- **Verifies:** `REQ-AI-SUM-03`, `UC-06`
- **Steps:** Generate draft (`summary_status="DRAFT"`), query student session endpoint before publishing, edit draft text and call `/summary/publish/`, then re-query student endpoint.
- **Expected Result:** Student endpoint hides unapproved `DRAFT` summary; after publishing (`summary_status="PUBLISHED"`), student endpoint renders the lecturer-edited 4-part summary.

#### `TC-AI-SUM-04`: Private Lecturer Teaching-Quality Review & Student Isolation
- **Target Classes & Methods:** `GeminiAIService.generate_session_summary_draft()`, `publish_session_summary()`, `delete_session_summary()`, `LectureSession.teaching_review`, `api_live_state`
- **Verifies:** `REQ-AI-SUM-04`, `UC-06`
- **Steps:** Generate a session summary draft (with mocked Gemini returning student summary + `teaching_review`), verify `teaching_review` (`overall_assessment`, `what_went_well`, `areas_for_improvement`, `actionable_recommendations`) is persisted and returned on `/summary/draft/` and lecturer `/live-state/`, publish the student summary, query student `/live-state/` and student course/portal HTML, then call `/summary/delete/`.
- **Expected Result:** Lecturer sees the structured `teaching_review` both before and after publishing; `video_summary_published` and all student-facing JSON/HTML responses contain **zero** `teaching_review` keys or text; `/summary/delete/` clears `teaching_review` alongside draft and published summaries.

#### `TC-AI-SUM-LIVE` (`test_live_gemini_summary_from_vtt_transcript` & `test_live_gemini_summary_from_audio_upload`): Opt-in Live Gemini Summary Smoke Tests
- **Target Classes & Methods:** `GeminiAIService.generate_session_summary_draft()`, `publish_session_summary()` against the real Gemini API
- **Verifies:** `REQ-AI-SUM-01`, `REQ-AI-SUM-02`, `REQ-AI-SUM-03`, `REQ-AI-SUM-04`, `REQ-NFR-04`
- **Run:** `docker compose exec -T -e RUN_LIVE_GEMINI=1 -e LIVE_LECTURE_VTT=<vtt_path> -e LIVE_LECTURE_AUDIO=<m4a_path> web pytest classroom/tests.py -k live_gemini_summary -s` (skipped unless env vars are set).
- **Expected Result:** Both `.vtt` transcript (`3.24 s`) and `.m4a` audio (`7.16 s`, 225 KB) uploads generate all 4 student summary sections plus the private lecturer `teaching_review` grounded in the lecture content, save as `DRAFT`, leave zero `smartclass_media_*` temp files on disk, and publish only the student sections cleanly to `PUBLISHED` (verified live with both student summary and `teaching_review` on 2026-11-30 — see `tools.md` §3.2).

#### `TC-AI-HW-01`: Dual Homework Submission (GitHub URL Validation & Direct Upload)
- **Target Classes & Methods:** `HomeworkSubmission`, `GitHubRepoService.fetch_public_repo_sources()`
- **Verifies:** `REQ-AI-HW-01`, `UC-07`
- **Steps:** Submit a valid public GitHub repo URL (`Submission 1`), direct source text (`Submission 2`), and an unreachable/private repo URL (`Submission 3`).
- **Expected Result:** All valid submissions persist (`201 Created`); `GitHubRepoService` filters out binary/vendor artifacts and respects byte caps on `Submission 1`, and records structured `fetch_error` on `Submission 3` without crashing batch processing.

#### `TC-AI-HW-02` & `TC-AI-HW-03`: Batch `0–100` Comparative Review & Privacy Isolation
- **Target Classes & Methods:** `GeminiAIService.run_batch_homework_review()`, `HomeworkAssignment`, `HomeworkSubmission`
- **Verifies:** `REQ-AI-HW-02`, `REQ-AI-HW-03`, `UC-07`
- **Steps:** Trigger `/api/v1/homework/<id>/analyze/` for cohort submissions (asserting `0 <= score <= 100`, qualitative feedback paragraph, and anonymized peer note returned). Request student review endpoint for Student A and lecturer matrix endpoint for the teacher.
- **Expected Result:** Each evaluated `HomeworkSubmission` holds integer `score` in `[0, 100]`, qualitative paragraph, and anonymized peer insight; Student A response includes *only* Student A's score/feedback/anonymized cohort context and contains **zero classmate names, IDs, GitHub URLs, or code**; Lecturer response contains the complete unmasked cohort matrix.

#### `TC-AI-HW-05` (`test_tc_ai_hw_05_prompt_contains_rubric_and_shared_mistake_rules`): Batch Prompt Contains Rubric & Shared-Mistake Rules
- **Target Classes & Methods:** `GeminiAIService.run_batch_homework_review()`
- **Verifies:** `REQ-AI-HW-05`
- **Steps:** Run a batch review with a mocked Gemini client and capture the `contents` sent to `generate_content`.
- **Expected Result:** The prompt includes the rubric-derivation rule (100-point rubric applied to every student), the "2 or more submissions" shared-mistake rule, the individual-mistake rule, the privacy rule (no names/IDs/URLs in peer insights), the `cohort_summary` instruction, and both submissions under the labels `S1` and `S2`, without any student ID. *(Deterministic; verifies the prompt, not the model's behavior.)*

#### `TC-AI-HW-05-LIVE` (`test_live_gemini_batch_review_shared_vs_individual_mistakes`): Opt-in Live Gemini Smoke Test
- **Target Classes & Methods:** `GeminiAIService.run_batch_homework_review()` against the real Gemini API
- **Verifies:** `REQ-AI-HW-02`, `REQ-AI-HW-05`
- **Run:** `docker compose exec -T -e RUN_LIVE_GEMINI=1 web pytest classroom/tests.py -k live_gemini -s` (skipped unless `RUN_LIVE_GEMINI=1` and `GEMINI_API_KEY` are set).
- **Steps:** Assignment without an explicit rubric; 3 students — two with the identical Q2 mistake, one with a unique Q3 mistake.
- **Expected Result:** Every student gets an integer score in `[0, 100]` and feedback; no peer insight contains any student name/ID; `evaluated_count == 3`. Shared vs. individual wording is reviewed manually from the printed output (last run: correct — see `tools.md` §3.2).

---

### 2.5b Student Hub & Homework Deadlines (`student_hub_view`, `student_course_detail_view`, `HomeworkAssignment.is_past_due`)

#### `TC-HUB-01` (`test_tc_student_hub_two_level_courses_lessons_and_homework`): Two-Level Student Hub
- **Target Classes & Methods:** `student_hub_view`, `student_course_detail_view`, `RosterService.find_by_student_id()`
- **Verifies:** `REQ-HUB-01`, `REQ-CORE-03`
- **Steps:** Submit an invalid ID at `/student/` (rejected), identify a roster student, open the course page, and verify course visibility.
- **Expected Result:** Invalid Israeli IDs are rejected; the hub lists only the student's courses (e.g. `HUB1`, never the unrelated `HUB2`) with live/closed lessons, published summaries and homework.

#### `TC-HW-DEADLINE-01` (`test_tc_hw_deadline_edit_and_delete`): Future-Only Deadline, Edit/Delete & Submission Delete
- **Target Classes & Methods:** `create_homework_view`, `edit_homework_view`, `delete_homework_view`, `HomeworkAssignment.is_past_due()`
- **Verifies:** `REQ-AI-HW-04`
- **Steps:** Create an assignment with a future due date (default time `23:59`), one with a past due date (rejected), and one with `no_deadline` set (stored as no deadline); then edit and delete assignments as the owning lecturer (and attempt it as another lecturer).
- **Expected Result:** Past deadlines are rejected (`Deadline must be in the future.`); `no_deadline` stores `due_at = None`; edit/delete succeed only for the owner. Past-due blocking of student submissions and submission deletion is enforced in `student_homework_view` / `api_delete_homework_submission` via `HomeworkAssignment.is_past_due`.

---

### 2.6 Non-Functional Verification (`TC-NFR-01` & `TC-NFR-02`)
- **`TC-NFR-01` (`REQ-NFR-01`, `REQ-NFR-02` — Concurrency, Latency & Bilingual UTF-8):** Verify 100-thread check-in + poll burst against PostgreSQL 16 (`0` duplicate rows, zero deadlocks, non-AI endpoints `< 300ms` p95) and verify Hebrew/English UTF-8 roundtrip in DB, HTML, CSV-BOM, and `.xlsx`.
- **`TC-NFR-02` (`REQ-NFR-03`, `REQ-NFR-04` — Cloud Portability, Privacy Purge & RFC 9457):** Verify clean Docker startup from fresh `postgres:16` database via env vars (`DATABASE_URL`, `SECRET_KEY`, `GEMINI_API_KEY`), verify zero persistent classroom photo/temp video files, and assert RFC 9457 `Content-Type: application/problem+json` across validation, conflict, auth, CV, and Gemini `503` errors.

---

### 2.7 AI Tutor (`TutorService`, `LessonMaterialService`, `LessonClosingService`)

#### `TC-TUT-01`: Lesson File Upload, Refusals & Limits
- **Target Classes & Methods:** `LessonMaterialService.add()`, `DocumentTextExtractor.extract()`
- **Verifies:** `REQ-TUT-01`, `UC-08`
- **Steps:** Upload supported files; upload unsupported, damaged, protected, oversized and scanned files; exceed the file and text limits, also with two uploads at once; try as a non-owner.
- **Expected Result:** Supported files are stored with their page or slide count; every refusal is explained (`422`); limits hold under concurrency; only the course's lecturer can add or remove.
- **Tests:** `test_lecturer_uploads_and_lists_supported_files`, `test_pdf_page_numbers_and_blank_pages`, `test_hebrew_line_keeps_word_order`, `test_pptx_slides_tables_groups_and_speaker_notes`, `test_damaged_file`, `test_password_protected_pdf`, `test_unsupported_types_are_rejected`, `test_bad_uploads_get_422`, `test_scans_without_readable_text_are_rejected`, `test_size_is_checked_before_the_file_is_read`, `test_file_count_limit`, `test_total_text_limit_never_keeps_part_of_a_file`, `test_two_uploads_at_once_cannot_pass_the_limit`, `test_only_the_course_lecturer_may_add_or_remove`, `test_csrf_is_enforced_on_upload_and_remove`

#### `TC-TUT-02`: Download Warning & Byte-Identical Download
- **Target Classes & Methods:** `lesson_materials_view`, `lesson_material_download_view`
- **Verifies:** `REQ-TUT-02`, `UC-08`
- **Steps:** Open the lecturer and student pages; download during and after the lesson; try without access; upload a Hebrew file name.
- **Expected Result:** The warning is shown; the download equals the upload; no access means no list and no download.
- **Tests:** `test_lecturer_page_always_shows_the_download_warning`, `test_student_page_has_the_lesson_files_card`, `test_download_is_byte_identical_during_and_after_the_lesson`, `test_hebrew_name_upload_and_download`, `test_no_access_means_no_list_and_no_download`

#### `TC-TUT-03`: Asking While the Lesson Is Open
- **Target Classes & Methods:** `TutorService.ask()`, `tutor_message_view`
- **Verifies:** `REQ-TUT-03`, `REQ-NFR-07`, `UC-08`
- **Steps:** Ask as students with and without access, in open and closed lessons and lessons without files; send empty and too long messages; send follow-ups; omit the CSRF token.
- **Expected Result:** Only valid questions in an open lesson with files are answered; history is limited; time limits are applied.
- **Tests:** `test_question_is_answered_and_saved_with_a_real_reference`, `test_only_students_with_access_can_use_the_tutor`, `test_closed_lesson_refuses_and_says_why`, `test_lesson_without_files_has_no_tutor`, `test_empty_or_too_long_message_is_refused`, `test_longest_allowed_message_and_bad_requests`, `test_history_is_limited`, `test_time_limits`, `test_the_retry_shares_one_deadline`, `test_changes_need_a_csrf_token`, `test_live_state_only_says_whether_the_tutor_is_available`

#### `TC-TUT-04`: Grounded Answers, References & Language Rules
- **Target Classes & Methods:** `TutorService`, `TutorAnswerSchema`
- **Verifies:** `REQ-TUT-04`, `REQ-TUT-05`, `UC-08`
- **Steps:** Return false and repeated references, unusable replies and non-lesson kinds from the fake AI; change the lesson files during a chat; inspect the prompt rules and the student page.
- **Expected Result:** Only existing references are shown (at most 5); an unusable reply is retried once; other kinds have no references; the rules require the question's language; answers are labelled AI-generated.
- **Tests:** `test_false_references_are_removed_repeats_dropped_and_five_kept`, `test_unusable_reply_is_asked_once_more`, `test_two_unusable_replies_give_an_error_that_is_not_counted`, `test_other_kinds_have_no_references`, `test_changed_files_are_used_and_earlier_messages_stay`, `test_rules_cover_language_plain_text_kinds_and_materials_only`, `test_student_page_labels_ai_answers_and_links_to_qa`, `test_live_gemini_tutor_covered_and_uncovered`

#### `TC-TUT-05`: Daily Limit, Failures, Resends & Parallel Answers
- **Target Classes & Methods:** `TutorService`, `TutorDailyUsage`, `GeminiClient`
- **Verifies:** `REQ-TUT-06`, `REQ-NFR-06`, `UC-08`
- **Steps:** Reach the limit, also with simultaneous messages; make the AI fail; resend a request; let a request expire; fill all answer slots.
- **Expected Result:** The limit cannot be passed; failures are refunded once; a resend does not create a second answer; a busy tutor refuses; the answer slot is always released.
- **Tests:** `test_daily_limit`, `test_daily_limit_applies_to_drafts`, `test_ai_failure_is_not_counted_and_can_be_retried`, `test_repeated_request_returns_the_saved_answer`, `test_two_messages_at_once_in_one_chat_give_one_answer`, `test_messages_sent_together_cannot_pass_the_daily_limit`, `test_recent_unfinished_request_blocks_new_messages`, `test_expired_request_is_returned_once_at_the_next_message`, `test_late_answer_of_an_expired_attempt_is_discarded`, `test_busy_tutor`, `test_slot_is_released_after_success_failure_and_limit`, `test_timeout_goes_to_next_model`, `test_missing_key_gives_students_a_plain_message`

#### `TC-TUT-06`: Draft & Approve a Question for the Lecturer
- **Target Classes & Methods:** `TutorService.draft()`, `TutorService.approve_draft()`
- **Verifies:** `REQ-TUT-07`, `UC-08`
- **Steps:** Request a draft with and without a chat; edit and approve it, anonymously and not; approve twice, from another browser, after closing and after deleting the chat.
- **Expected Result:** Nothing is posted before approval; the edited text is posted exactly once; invalid approvals are refused.
- **Tests:** `test_a_draft_is_suggested_counted_and_nothing_is_posted`, `test_a_draft_needs_a_chat`, `test_a_new_draft_replaces_the_previous_one`, `test_the_edited_text_is_posted_once_to_qa`, `test_anonymous_to_classmates_but_not_to_the_lecturer`, `test_a_bad_text_or_name_is_refused_and_the_draft_stays`, `test_two_approvals_at_once_post_once`, `test_another_student_or_browser_cannot_approve`, `test_closing_loses_the_draft_and_keeps_posted_questions`, `test_deleting_the_chat_loses_the_draft`, `test_the_page_offers_to_ask_the_lecturer`

#### `TC-TUT-07`: Chat Privacy: Browser Key, Identity Change & Deletion
- **Target Classes & Methods:** `TutorConversation`, `tutor_chat_view`, cookie helpers in `views.py`
- **Verifies:** `REQ-TUT-08`, `REQ-NFR-05`, `UC-08`
- **Steps:** Open the chat from another browser, with a forged key and as another student; change identity; delete the chat; check the Django admin registry.
- **Expected Result:** Only the same browser and identity see the chat; deletion does not reset the limit; tutor models are not in the admin.
- **Tests:** `test_browser_key_cookie`, `test_another_browser_or_a_forged_key_sees_nothing`, `test_the_key_alone_does_not_open_another_students_chat`, `test_identity_change_or_clear_removes_the_key`, `test_student_deletes_the_chat_without_resetting_the_limit`, `test_deleting_a_chat_returns_an_unfinished_message`, `test_tutor_models_are_not_registered_in_admin`

#### `TC-TUT-08`: No Identities Sent to the AI & Hidden Instructions
- **Target Classes & Methods:** `TutorService`, `LessonClosingService`, `GeminiAIService.redact_values()`
- **Verifies:** `REQ-TUT-09`, `REQ-NFR-05`
- **Steps:** Capture the prompts of answers, drafts, summaries and homework grading; put instructions and block delimiters into files and messages.
- **Expected Result:** Recorded names and IDs are not sent (typed text in tutor questions is sent as typed); data cannot close its block; grading results reach the right student through labels.
- **Tests:** `test_prompt_has_all_files_first_history_and_no_identity`, `test_draft_prompt_has_the_chat_and_no_identity`, `test_prompt_has_no_recorded_name_or_id_and_data_stays_data`, `test_no_names_ids_or_repo_urls_are_sent`, `test_results_reach_the_right_student_in_any_order`, `test_hidden_instructions_stay_inside_the_data_blocks`

#### `TC-TUT-09`: Closing Deletes Chats & Reopening Starts Empty
- **Target Classes & Methods:** `LessonClosingService.close()`, `open()`, `toggle()`
- **Verifies:** `REQ-TUT-10`, `REQ-NFR-05`, `UC-08`
- **Steps:** Close and reopen lessons with chats, unfinished requests and answers or drafts in progress; close twice at once; roll the closing back.
- **Expected Result:** Chats are deleted in the closing transaction; unfinished messages are refunded once; late answers are not shown; one summary per closing.
- **Tests:** `test_closing_deletes_all_chats_and_reopening_starts_empty`, `test_closing_returns_unfinished_messages_once`, `test_lesson_closes_during_an_answer`, `test_closing_or_deleting_during_a_draft`, `test_closing_twice_at_once_gives_one_summary`, `test_nothing_starts_if_closing_is_rolled_back`, `test_reopening_and_closing_again_adds_a_second_summary`

#### `TC-TUT-10`: Anonymous Confusion Summary
- **Target Classes & Methods:** `LessonClosingService`, `ConfusionSummary`, `confusion_summaries_view`
- **Verifies:** `REQ-TUT-10`, `REQ-NFR-05`, `REQ-NFR-07`, `UC-08`
- **Steps:** Close lessons with few and many students; return small topics and titles that name or quote a student; make the AI fail once and twice; read as the owner and others.
- **Expected Result:** Students are counted in code, small or identifying topics are dropped, closing does not wait, one retry is made, failure is reported and only the owner reads summaries.
- **Tests:** `test_students_are_counted_in_code_and_small_topics_are_hidden`, `test_one_student_in_two_browsers_is_one_student`, `test_two_students_in_three_browsers_need_no_ai`, `test_titles_that_name_or_quote_a_student_are_dropped`, `test_labels_are_never_saved_or_shown`, `test_deleted_messages_are_left_out`, `test_closing_without_messages_is_not_enough_at_once`, `test_closing_does_not_wait_for_the_ai`, `test_one_retry_succeeds`, `test_failure_after_the_retry`, `test_both_attempts_share_the_time_limit`, `test_lesson_closes_even_if_the_thread_cannot_start`, `test_old_pending_summary_is_shown_as_failed`, `test_only_the_course_lecturer_can_read_summaries`, `test_lecturer_page_has_the_card_and_warns_before_closing`, `test_live_gemini_summary_of_a_shared_confusion`

#### `TC-TUT-MAN`: Checks That Need People or Measurements (**not done**)
- **Verifies:** `REQ-TUT-04`, `REQ-TUT-05`, `REQ-NFR-06`, `REQ-NFR-07`
- **Real slides evaluation (not done):** at least 20 questions on real course slides, 5 or more not covered; targets from the specification: at least 85% of covered answers correct, all references existing and at least 90% relevant, at least 90% of uncovered questions admitted as such.
- **Student trial (not done):** at least 5 students; a first question within 30 seconds of entering the lesson and an average "this helped me understand" rating of at least 4 out of 5.
- **Real answer times (not done):** 90% of real answers within 15 s, measured together with the real slides evaluation.

---

## 3. Complete Requirements Traceability Matrix (RTM)

| SoW Section | SRS Req ID | Requirement Summary | Use Case | SDD Service / Component | EDD Class & Method | STD Test Case |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| Foundation | `REQ-CORE-01` | Multi-teacher Django auth & course ownership | `UC-01` | Auth & Controllers | `LecturerUser`, `Course` | `TC-CORE-01` |
| Foundation | `REQ-CORE-02` | CSV/XLSX roster upload (`Student ID`, `Full Name`) | `UC-01` | `RosterService` | `RosterService.import_roster_file()`, `CourseRosterEntry` | `TC-CORE-02` |
| Foundation | `REQ-CORE-03` | Passwordless Student `ID + Full Name` entry, signed-cookie identity | `UC-02`..`07` | Registration & Interactions | `AttendanceRegistrationService`, `ClassroomInteractionService` | `TC-CORE-03` |
| Part 1 | `REQ-ATT-01` | 15s HMAC QR SVG + corner 4-digit PIN (`30s` grace; QR `45s` without saved identity) | `UC-02` | `AttendanceTokenService` | `AttendanceTokenService.generate_token_and_pin()`, `verify_token_or_pin()` | `TC-ATT-01` |
| Part 1 | `REQ-ATT-02` | ID roster match & `Pending (Not on Roster)` moderation | `UC-02` | `RosterService`, `AttendanceRegistrationService` | `RosterService.find_by_student_id()`, `moderate_pending()` | `TC-ATT-02` |
| Part 1 | `REQ-ATT-03` | Signed device cookie anti-cheat (`409` lock) | `UC-02` | `AttendanceRegistrationService` | `AttendanceRegistrationService.register_check_in()`, `AttendanceRecord` | `TC-ATT-03` |
| Part 1 | `REQ-ATT-04` | Configurable late cutoff & manual status toggles | `UC-02`, `UC-03` | `AttendanceRegistrationService` | `LectureSession.late_cutoff_minutes`, `set_manual_status()` | `TC-ATT-04` |
| Part 1 | `REQ-ATT-05` | Local CPU OpenCV+YOLO ONNX headcount & image purge | `UC-02` | `PhotoHeadcountService` | `PhotoHeadcountService.count_students_from_bytes()`, `adjust_headcount()` | `TC-ATT-05` |
| Part 2 | `REQ-XLS-01` | Online search, filter & 1-click inline moderation | `UC-03` | `AttendanceRegistrationService` | `AttendanceController`, `moderate_pending()` | `TC-XLS-01` |
| Part 2 | `REQ-XLS-02` | Per-lecture & full-course matrix CSV/XLSX exports | `UC-03` | `SpreadsheetExportService` | `export_session_csv/xlsx()`, `export_course_matrix_csv/xlsx()` | `TC-XLS-02` |
| Part 2 | `REQ-XLS-03` | Pending flag, Rejected omission & Photo Gap block | `UC-03` | `SpreadsheetExportService` | `SpreadsheetExportService`, `LectureSession.qr_vs_photo_gap()` | `TC-XLS-03` |
| Part 3 | `REQ-QA-01` | `Question`/`Suggestion` tags & peer anonymity | `UC-04` | `ClassroomInteractionService` | `Comment.visible_author()`, `post_comment()` | `TC-QA-01` |
| Part 3 | `REQ-QA-02` | 1-level replies, resolve/pin & atomic `F()` upvotes | `UC-04` | `ClassroomInteractionService` | `CommentReply`, `post_reply()`, `upvote_comment()`, `toggle_resolve()` | `TC-QA-02` |
| Part 3 | `REQ-QA-03` | Seamless `LIVE` to `OFFLINE` Q&A persistence | `UC-04` | `ClassroomInteractionService` | `LectureSession.is_active()`, `post_comment()` | `TC-QA-03` |
| Part 3 | `REQ-QA-04` | Projector shows author names & replies | `UC-04` | `ClassroomInteractionService` | `public_author_display` in `serialize_comments`/live-state, `projector.html` | `TC-QA-02` |
| Part 4 | `REQ-POLL-01` | Preset & custom `2–5` option survey polls | `UC-05` | `ClassroomInteractionService` | `Poll`, `PollOption`, `launch_poll()` | `TC-POLL-01` |
| Part 4 | `REQ-POLL-02` | Sequential active poll & Session Poll History | `UC-05` | `ClassroomInteractionService` | `ClassroomInteractionService.launch_poll()`, `Poll` | `TC-POLL-02` |
| Part 4 | `REQ-POLL-03` | Blind pre-vote results & single-vote constraint | `UC-05` | `ClassroomInteractionService` | `PollVote`, `cast_vote()` | `TC-POLL-03` |
| Part 5 | `REQ-AI-SUM-01` | Multi-format `.vtt`/`.srt`/`.txt`/paste/video input | `UC-06` | `GeminiAIService` | `GeminiAIService.generate_session_summary_draft()` | `TC-AI-SUM-01`, `TC-AI-SUM-LIVE` |
| Part 5 | `REQ-AI-SUM-02` | Gemini-only 4-part summary, temp cleanup & `503` error | `UC-06` | `GeminiAIService` | `GeminiAIService.generate_session_summary_draft()` | `TC-AI-SUM-02`, `TC-AI-SUM-LIVE` |
| Part 5 | `REQ-AI-SUM-03` | Draft review/edit & explicit publish gate | `UC-06` | `GeminiAIService` | `GeminiAIService.publish_session_summary()`, `LectureSession.summary_status` | `TC-AI-SUM-03` |
| Part 5 | `REQ-AI-SUM-04` | Private lecturer teaching-quality review (never exposed to students) | `UC-06` | `GeminiAIService` | `LectureSession.teaching_review`, `generate_session_summary_draft()` | `TC-AI-SUM-04`, `TC-AI-SUM-LIVE` |
| Part 6 | `REQ-AI-HW-01` | Public GitHub repo URL & code/file submission | `UC-07` | `GitHubRepoService` | `HomeworkSubmission`, `GitHubRepoService.fetch_public_repo_sources()` | `TC-AI-HW-01` |
| Part 6 | `REQ-AI-HW-02` | Gemini batch comparative `0–100` score & feedback | `UC-07` | `GeminiAIService` | `GeminiAIService.run_batch_homework_review()`, `HomeworkAssignment` | `TC-AI-HW-02` |
| Part 6 | `REQ-AI-HW-03` | Student privacy isolation vs. Lecturer cohort matrix | `UC-07` | `GeminiAIService` | `HomeworkSubmission`, `HomeworkController` | `TC-AI-HW-03` |
| Part 6 | `REQ-AI-HW-04` | Future-only deadlines, edit/delete, submission delete | `UC-07` | Homework views | `HomeworkAssignment.is_past_due()`, `edit_homework_view`, `api_delete_homework_submission` | `TC-HW-DEADLINE-01` |
| Part 6 | `REQ-AI-HW-05` | Auto-derived rubric & class-wide shared-mistake feedback | `UC-07` | `GeminiAIService` | `run_batch_homework_review()` prompt + `HomeworkBatchReviewSchema` | `TC-AI-HW-05` (prompt) + `TC-AI-HW-05-LIVE` (opt-in live) |
| Hub | `REQ-HUB-01` | Two-level Student Hub | `UC-02`..`07` | Student views | `student_hub_view`, `student_course_detail_view` | `TC-HUB-01` |
| Part 7 | `REQ-TUT-01` | Lesson files: upload, checks, limits (FR-001–003) | `UC-08` | `LessonMaterialService` | `LessonMaterialService.add()`, `DocumentTextExtractor.extract()` | `TC-TUT-01` |
| Part 7 | `REQ-TUT-02` | Download as uploaded & warning (FR-004–005) | `UC-08` | `LessonMaterialService` | `lesson_material_download_view` | `TC-TUT-02` |
| Part 7 | `REQ-TUT-03` | Free questions while open (FR-006, 010, 011) | `UC-08` | `TutorService` | `TutorService.ask()` | `TC-TUT-03` |
| Part 7 | `REQ-TUT-04` | Grounded answers & references (FR-007–009) | `UC-08` | `TutorService`, `GeminiClient` | `TutorAnswerSchema`, `TutorService.ask()` | `TC-TUT-04`, `TC-TUT-MAN` |
| Part 7 | `REQ-TUT-05` | Language, direction & AI label (FR-012–013) | `UC-08` | `TutorService`, tutor page | `TUTOR_RULES`, `_student_tutor.html` | `TC-TUT-04`, `TC-TUT-MAN` |
| Part 7 | `REQ-TUT-06` | Daily limit & failures (FR-014–015) | `UC-08` | `TutorService` | `TutorDailyUsage`, `TutorService.remaining_today()` | `TC-TUT-05` |
| Part 7 | `REQ-TUT-07` | Draft, approve, post once (FR-016–018) | `UC-08` | `TutorService` | `draft()`, `approve_draft()` | `TC-TUT-06` |
| Part 7 | `REQ-TUT-08` | Chat privacy & deletion (FR-022–024) | `UC-08` | `TutorService`, tutor views | `TutorConversation`, `delete_chat()` | `TC-TUT-07` |
| Part 7 | `REQ-TUT-09` | No identities to AI, injection (FR-021, 025) | `UC-08` | `TutorService`, `LessonClosingService`, `GeminiAIService` | `as_data()`, `redact_values()` | `TC-TUT-08` |
| Part 7 | `REQ-TUT-10` | Closing: deletion & anonymous summary (FR-019, 020, 026, 027) | `UC-08` | `LessonClosingService` | `close()`, `ConfusionSummary` | `TC-TUT-09`, `TC-TUT-10` |
| NFRs | `REQ-NFR-01` | Classroom concurrency & `<300ms` latency | All | PostgreSQL + ORM | `UniqueConstraint`, `F()` atomic updates | `TC-NFR-01` |
| NFRs | `REQ-NFR-02` | Bilingual Hebrew/English UTF-8 & BOM support | All | Templates & `SpreadsheetExportService` | `csv` UTF-8-BOM, `openpyxl` `.xlsx` | `TC-NFR-01` |
| NFRs | `REQ-NFR-03` | Container-only Docker & GCP Cloud Run portability | All | Runtime Container | 12-factor env config (`DATABASE_URL`, `postgres:16`) | `TC-NFR-02` |
| NFRs | `REQ-NFR-04` | Immediate CV/media purge & RFC 9457 errors | All | `PhotoHeadcountService`, `ProblemDetailsErrorHandler` | `count_students_from_bytes()`, `application/problem+json` | `TC-NFR-02` |
| NFRs | `REQ-NFR-05` | Tutor privacy | `UC-08` | `TutorService`, `LessonClosingService` | `delete_lesson_chats()`, `redact_values()` | `TC-TUT-07` to `TC-TUT-10` |
| NFRs | `REQ-NFR-06` | 30-student load target | `UC-08` | `TutorService` | `_AnswerSlot` | `TC-TUT-05`; load script `scripts/tutor_load_test.py` (met locally) |
| NFRs | `REQ-NFR-07` | AI time limits | `UC-08` | `GeminiClient` | `GeminiClient.generate()`, `settings.py` | `TC-TUT-03`, `TC-TUT-10`; answer times `TC-TUT-MAN` (not done) |
