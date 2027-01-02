# Smart Class — Software Test Plan & Test Descriptions (STP / STD)

**Project:** Smart Class — Web-Based Classroom Engagement & AI Assessment Tool
**Course:** Introduction to Software Engineering (OOP/OOD), Ariel University
**Standard Alignment:** IEEE 829 / Lecture 02a & Lecture 03a (Class-Mapped Testing & RTM)
**Document Role:** Assignment Ex2 To-Do #9 (*Testing Strategy Addressing Every Domain & Service Class*)

---

## 1. Software Test Plan (STP)

### 1.1 Test Scope & Execution Environment
All tests execute strictly inside the **Docker Compose (`python:3.12-slim` + `postgres:16`)** environment so database constraints, `F()` SQL atomicity, bilingual UTF-8 encoding, and OpenCV/ONNX runtime dependencies are verified under production-identical conditions. Local host `.venv` and SQLite are never used. **Current status:** the full suite (`docker compose exec -T web pytest classroom/tests.py`) runs 39 tests: 36 pass by default and 3 opt-in live-Gemini tests (`TC-AI-SUM-LIVE`, `TC-AI-HW-05-LIVE`) are skipped unless `RUN_LIVE_GEMINI=1` (all 3 live tests passed against the real Gemini API).

### 1.2 Test Levels & Strategy
1. **Unit & Service Tests:** Target individual domain models and pure services (`RosterService`, `AttendanceTokenService`, `PhotoHeadcountService`, `SpreadsheetExportService`, `GitHubRepoService`).
2. **PostgreSQL Integration & API Contract Tests:** Exercise Django controllers against real `postgres:16` transactions, verifying HTTP status codes, signed device cookies, ownership permissions, and RFC 9457 `application/problem+json` error payloads.
3. **Concurrency / Race Tests:** Multi-threaded `ThreadPoolExecutor` bursts verifying `UniqueConstraint` and `F()` atomic updates across simultaneous check-ins, votes, and upvotes.
4. **External Dependency Isolation vs. Live Smoke:**
   - CI suite mocks external HTTP responses from `google-genai` and GitHub REST API while testing retry/error handling (`503` on Gemini failure — **no mock fallback generator**).
   - Pre-demo manual/live smoke checks verify real `GEMINI_API_KEY` media summarization, GitHub batch `0–100` grading, and CPU `YOLOv8n`/`YOLO11n` ONNX counting against real classroom photos.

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
- **Steps:** Submit check-in, comment, and homework payloads omitting either `student_id` or `student_name` (and valid requests supplying both without login credentials).
- **Expected Result:** Requests missing either field fail with `422 Unprocessable Entity`; requests supplying both succeed without password login.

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

#### `TC-ATT-06`: Labeled Photo Headcount Accuracy Suite (`tests/picture_count/`)
- **Target Classes & Methods:** `PhotoHeadcountService.count_persons_in_memory()`
- **Verifies:** `REQ-ATT-05`
- **Dataset Convention:** Place classroom photos in `tests/picture_count/` named `<number>_students.<ext>` (supported: `.jpg`, `.jpeg`, `.png`, `.webp`). The test runner (`tests/picture_count/test_picture_count.py`) automatically discovers every matching image and asserts the detected count is within `±1` of `<number>`.
- **Baseline Images:** `5_students.jpg`, `8_students.png`, `9_students.webp`, `11_students.jpg`, `13_students.webp`, `15_students.jpg` (default `conf_threshold = 0.20`, `nms_threshold = 0.40`).
- **How to Run:** `docker exec smart-class-web-1 pytest tests/picture_count/ -v`
- **Expected Result:** Every labeled image in `tests/picture_count/` returns a headcount within `±1` of the `<number>` prefix in its filename.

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
- **Expected Result:** The prompt includes the rubric-derivation rule (100-point rubric applied to every student), the "2 or more submissions" shared-mistake rule, the individual-mistake rule, the privacy rule (no names/IDs/URLs in peer insights), the `cohort_summary` instruction, and every submission's `STUDENT_ID`. *(Deterministic; verifies the prompt, not the model's behavior.)*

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

## 3. Complete Requirements Traceability Matrix (RTM)

| SoW Section | SRS Req ID | Requirement Summary | Use Case | SDD Service / Component | EDD Class & Method | STD Test Case |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| Foundation | `REQ-CORE-01` | Multi-teacher Django auth & course ownership | `UC-01` | Auth & Controllers | `LecturerUser`, `Course` | `TC-CORE-01` |
| Foundation | `REQ-CORE-02` | CSV/XLSX roster upload (`Student ID`, `Full Name`) | `UC-01` | `RosterService` | `RosterService.import_roster_file()`, `CourseRosterEntry` | `TC-CORE-02` |
| Foundation | `REQ-CORE-03` | Passwordless Student `ID + Full Name` entry | `UC-02`..`07` | Registration & Interactions | `AttendanceRegistrationService`, `ClassroomInteractionService` | `TC-CORE-03` |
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
| NFRs | `REQ-NFR-01` | Classroom concurrency & `<300ms` latency | All | PostgreSQL + ORM | `UniqueConstraint`, `F()` atomic updates | `TC-NFR-01` |
| NFRs | `REQ-NFR-02` | Bilingual Hebrew/English UTF-8 & BOM support | All | Templates & `SpreadsheetExportService` | `csv` UTF-8-BOM, `openpyxl` `.xlsx` | `TC-NFR-01` |
| NFRs | `REQ-NFR-03` | Container-only Docker & GCP Cloud Run portability | All | Runtime Container | 12-factor env config (`DATABASE_URL`, `postgres:16`) | `TC-NFR-02` |
| NFRs | `REQ-NFR-04` | Immediate CV/media purge & RFC 9457 errors | All | `PhotoHeadcountService`, `ProblemDetailsErrorHandler` | `count_students_from_bytes()`, `application/problem+json` | `TC-NFR-02` |
