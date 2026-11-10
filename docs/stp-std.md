# Testing Strategy: Software Test Plan (STP), Test Descriptions (STD) & Traceability Matrix (To-Do #8)

**Project:** SmartClass — Web-Based Teaching & AI Learning Tool  
**Standard:** Lecture 02a STP/STD & Traceability Standard (Slides 18–19)  
**Deliverable:** Ex2 To-Do #8 (*"Define a testing strategy; make sure to address the classes as in 7"*)  
**Traces To:** [`docs/srs.md`](./srs.md), [`docs/edd.md`](./edd.md)  

---

## 1. Software Test Plan (STP)

### 1.1 Scope & Classes Under Test
In direct fulfillment of Ex2 To-Do #8, this testing strategy verifies **every low-level domain model class and service class** defined in the UML Class Diagram in [`docs/edd.md`](./edd.md):

| Layer | Classes Under Test (from EDD Section 1) | Primary Verification Focus |
| :--- | :--- | :--- |
| **Domain Entity Classes (`classroom/models.py`)** | `Course`, `LectureSession`, `AttendanceRecord`, `Comment`, `Poll`, `PollOption`, `PollVote`, `HomeworkAssignment`, `HomeworkSubmission` | Schema integrity, default states, `UniqueConstraint` enforcement (`unique_session_student_attendance`, `unique_poll_student_vote`), percentage calculations, and state transitions. |
| **Core Service Classes (`classroom/services.py`)** | `AttendanceTokenService`, `AttendanceRegistrationService`, `SpreadsheetExportService`, `ClassroomInteractionService`, `AIService` | 15s HMAC token & 4-digit PIN derivation, 1-bucket (`t` and `t-1`) grace window validation, anti-buddy device lock, UTF-8-BOM CSV & `.xlsx` binary generation, atomic `F()` increments, and LLM graceful degradation. |
| **API & View Controllers (`classroom/views.py`)** | `CheckInAPIController`, `LiveStateAPIController`, `ExportController`, `CommentAPIController`, `PollAPIController`, `AIController` | End-to-end HTTP status codes (`200`, `201`, `403`, `404`, `409`, `422`), signed cookies, and **RFC 9457 Problem Details** JSON error contracts. |

### 1.2 Four Test Levels
1. **Level 1 — Class Unit Tests (`TestCase`):** Isolated testing of methods on `LectureSession`, `Poll`, `PollOption`, and `AttendanceTokenService` (deterministic HMAC math at fixed timestamps $T$, $T+15$, and $T+45$).
2. **Level 2 — Service & Database Integration Tests (`TestCase`):** Testing `AttendanceRegistrationService`, `SpreadsheetExportService`, `ClassroomInteractionService`, and `AIService` against the relational database.
3. **Level 3 — Concurrency & Race-Condition Tests (`TransactionTestCase`):** Firing multi-threaded/parallel duplicate check-in requests, parallel poll votes, and parallel comment upvotes to prove zero race-condition corruption (Lecture 04a Slide 10 & Slide 23).
4. **Level 4 — System / API Acceptance Tests (`Client`):** Full HTTP request-response verification of all user flows (`UC-01` through `UC-06`), including cookie persistence and RFC 9457 error formatting.

### 1.3 Testing Tools & Execution Environment
* **Test Runner:** Django Test Runner executed exclusively inside Docker (`docker compose run --rm web python manage.py test`) built on Python `unittest`.
* **Entry Criteria:** Docker image built and database migrations applied (`python manage.py migrate`); deterministic test clock injectable into `AttendanceTokenService`.
* **Exit Criteria (Definition of Done):** 100% of STD test cases passing (`0` errors, `0` failures), every EDD class covered by at least one dedicated test case, and zero untraced requirements in the Traceability Matrix.

---

## 2. Software Test Descriptions (STD) — Mapped to EDD Classes

### 2.1 Attendance & Token Classes (`LectureSession`, `AttendanceRecord`, `AttendanceTokenService`, `AttendanceRegistrationService`)

#### `TC-ATT-01`: `LectureSession` Creation & State Transitions
* **Target Classes & Methods:** `Course`, `LectureSession.close_session()`, `LectureSession.reopen_session()`
* **Verifies:** `REQ-ATT-01`, `UC-01`
* **Preconditions:** A `Course(code="CS101", name="Intro to SE")` exists.
* **Steps:**
  1. Instantiate `LectureSession(course=course, title="Lecture 5", session_code="LEC5")`.
  2. Assert `session.is_active == True` and `len(session.secret_seed) >= 16`.
  3. Call `session.close_session()` and assert `session.is_active == False`.
  4. Call `session.reopen_session()` and assert `session.is_active == True`.
* **Expected Result:** Session transitions cleanly between active and closed states.

#### `TC-ATT-02`: `AttendanceTokenService` 15s HMAC Token, 4-Digit PIN & SVG QR Generation
* **Target Classes & Methods:** `AttendanceTokenService.get_time_bucket()`, `AttendanceTokenService.generate_token_and_pin()`, `AttendanceTokenService.generate_qr_svg()`
* **Verifies:** `REQ-ATT-02`, `UC-01`
* **Preconditions:** Active `LectureSession` with fixed `secret_seed`.
* **Steps:**
  1. Call `generate_token_and_pin(session, bucket=1000)` at $T = 15000.0\text{ s}$.
  2. Call `generate_token_and_pin(session, bucket=1001)` at $T = 15015.0\text{ s}$ (15 seconds later).
  3. Call `generate_qr_svg("https://smartclass.run.app/attend/LEC5/?t=" + token)`.
* **Expected Result:** Token is a 12-char hex string; PIN is a 4-digit numeric string (`0000`–`9999`); bucket `1000` and bucket `1001` produce completely different tokens/PINs; SVG string contains valid `<svg` markup.

#### `TC-ATT-03`: `AttendanceTokenService` Sliding 1-Bucket Grace Window & 30s Expiration
* **Target Classes & Methods:** `AttendanceTokenService.verify_token_or_pin()`
* **Verifies:** `REQ-ATT-03`, `NFR-SEC-01`, `UC-01` (Flows `4` and `4a`)
* **Preconditions:** Token $T_{100}$ and PIN $P_{100}$ generated at bucket $100$ ($T = 1500\text{ s}$).
* **Steps:**
  1. Verify $T_{100}$ and $P_{100}$ at $T = 1505\text{ s}$ (same bucket $100$).
  2. Verify $T_{100}$ and $P_{100}$ at $T = 1520\text{ s}$ (next bucket $101$ — inside 1-bucket grace window).
  3. Verify $T_{100}$ and $P_{100}$ at $T = 1535\text{ s}$ (bucket $102$ — 35s elapsed, outside grace window).
* **Expected Result:** Steps 1 and 2 return `(True, "QR_SCAN")` / `(True, "MANUAL_PIN")`; Step 3 returns `(False, None)` and API returns `HTTP 403 Forbidden` (RFC 9457).

#### `TC-ATT-04`: `AttendanceRegistrationService` Scan-to-Register & Corner PIN Registration
* **Target Classes & Methods:** `AttendanceRegistrationService.register_attendance()`, `CheckInAPIController`
* **Verifies:** `REQ-ATT-04`, `NFR-USA-01`, `UC-01`
* **Preconditions:** Active session `LEC5`.
* **Steps:**
  1. `POST /api/v1/sessions/LEC5/checkin/` with valid QR `token`, `student_id="318920100"`, `student_name="Dana Levi"`.
  2. `POST /api/v1/sessions/LEC5/checkin/` (from a fresh client) with valid 4-digit corner `pin`, `student_id="318920200"`, `student_name="Noam Cohen"`.
* **Expected Result:** Both return `201 Created`; database contains 2 `AttendanceRecord` rows with `verification_method="QR_SCAN"` and `"MANUAL_PIN"` respectively.

#### `TC-ATT-05`: Duplicate Check-In & Concurrency Stress Test (`UniqueConstraint`)
* **Target Classes & Methods:** `AttendanceRecord` (`unique_session_student_attendance`), `AttendanceRegistrationService.register_attendance()`
* **Verifies:** `REQ-ATT-05`, `NFR-PERF-01`, `NFR-REL-01`, `UC-01` (Flow `5a`)
* **Preconditions:** Active session `LEC5`; student `"318920100"` already checked in (or 20 parallel check-in calls fired for `"318920100"`).
* **Steps:**
  1. Attempt a second check-in for `student_id="318920100"` in session `LEC5`.
  2. Query `AttendanceRecord.objects.filter(session=session, student_id="318920100").count()`.
* **Expected Result:** Second attempt returns `HTTP 409 Conflict` with RFC 9457 body (`"title": "Already Checked In"`); database row count is strictly `1`.

#### `TC-ATT-06`: Anti-Buddy-Check-In Device Lock Security Test
* **Target Classes & Methods:** `AttendanceRegistrationService.register_attendance()`, `CheckInAPIController`
* **Verifies:** `REQ-ATT-06`, `UC-01` (Flow `5b`)
* **Preconditions:** Mobile browser client checks in `student_id="318920100"` and receives signed device cookie.
* **Steps:**
  1. Using the same client session (carrying the signed cookie), send `POST /api/v1/sessions/LEC5/checkin/` with a different `student_id="318920999"`.
* **Expected Result:** Request is rejected with `HTTP 403 Forbidden` (RFC 9457 `"title": "Device Locked to Another Student"`), and `"318920999"` is not recorded.

---

### 2.2 Spreadsheet Export Class (`SpreadsheetExportService`)

#### `TC-ATT-07`: Online & Offline CSV (UTF-8-BOM) and Excel (`.xlsx`) Export Verification
* **Target Classes & Methods:** `SpreadsheetExportService.export_session_csv()`, `SpreadsheetExportService.export_session_xlsx()`, `ExportController`
* **Verifies:** `REQ-ATT-07`, `NFR-PERF-02`, `UC-02`
* **Preconditions:** Session `LEC5` has checked-in students with both English and Hebrew names (`"Dana Levi"`, `"יונתן צפניה"`).
* **Steps:**
  1. Call `GET /api/v1/sessions/LEC5/export/csv/`.
  2. Call `GET /api/v1/sessions/LEC5/export/xlsx/`.
* **Expected Result:** CSV response starts with UTF-8 BOM `\ufeff` and contains all student IDs, names, timestamps, and verification methods; `.xlsx` response is a valid ZIP/OpenXML workbook parseable by `openpyxl.load_workbook()` with matching cell rows; both complete in `< 500 ms`.

---

### 2.3 Classroom Interaction Classes (`Comment`, `Poll`, `PollOption`, `PollVote`, `ClassroomInteractionService`)

#### `TC-COM-01`: Live vs. Offline Comment Tagging & Validation
* **Target Classes & Methods:** `Comment`, `ClassroomInteractionService.add_comment()`
* **Verifies:** `REQ-COM-01`, `UC-03`
* **Steps:**
  1. Submit comment while `session.is_active == True` $\to$ assert `comment.is_live == True`.
  2. Close session (`session.close_session()`) and submit second comment $\to$ assert `comment2.is_live == False` (`OFFLINE`).
  3. Submit empty comment `""` $\to$ assert `HTTP 422 Unprocessable Entity`.
* **Expected Result:** Live and offline comments are accurately tagged; empty comments are rejected.

#### `TC-COM-02` & `TC-COM-03`: Atomic Comment Upvoting & Lecturer Moderation
* **Target Classes & Methods:** `ClassroomInteractionService.upvote_comment()`, `ClassroomInteractionService.toggle_comment_moderation()`
* **Verifies:** `REQ-COM-02`, `REQ-COM-03`, `UC-03`
* **Steps:**
  1. Invoke `POST /api/v1/comments/<id>/upvote/` 5 times.
  2. Invoke `POST /api/v1/comments/<id>/moderate/` with `{"action": "resolve"}` and `{"action": "pin"}`.
* **Expected Result:** `comment.upvotes == 5`; `comment.is_resolved == True` and `comment.is_pinned == True`.

#### `TC-POL-01`, `TC-POL-02` & `TC-POL-03`: Instant Poll Creation, Single-Vote Constraint & Live Percentages
* **Target Classes & Methods:** `Poll`, `PollOption.percentage()`, `PollVote`, `ClassroomInteractionService.create_poll()`, `ClassroomInteractionService.cast_vote()`
* **Verifies:** `REQ-POL-01`, `REQ-POL-02`, `REQ-POL-03`, `UC-04`
* **Steps:**
  1. Lecturer creates Poll with options `["Understood", "Need Review"]`.
  2. Student `"318920100"` votes for `"Understood"` $\to$ returns `201 Created`.
  3. Student `"318920100"` attempts to vote again $\to$ returns `409 Conflict` (`UniqueConstraint(poll, student_id)`).
  4. Student `"318920200"` votes for `"Need Review"` $\to$ returns `201 Created`.
  5. Query live poll state.
* **Expected Result:** `poll.total_votes() == 2`, each option has `vote_count == 1` and `percentage == 50.0%`.

---

### 2.4 AI / LLM Classes (`HomeworkAssignment`, `HomeworkSubmission`, `AIService`)

#### `TC-VID-01` & `TC-VID-02`: ML Lecture Video Summary & Graceful Degradation
* **Target Classes & Methods:** `LectureSession.video_summary`, `AIService.summarize_lecture_video()`
* **Verifies:** `REQ-VID-01`, `REQ-VID-02`, `NFR-REL-02`, `UC-05`
* **Steps:**
  1. `POST /api/v1/sessions/LEC5/video-summary/` with a sample class transcript on Software Engineering & UML diagrams.
* **Expected Result:** Returns `200 OK` and persists a structured `video_summary` JSON containing non-empty `executive_summary`, `key_concepts` list, and `action_items` list (even when running in offline/fallback mode).

#### `TC-HW-01` & `TC-HW-02`: Deep LLM Homework Review & Cohort Comparison
* **Target Classes & Methods:** `HomeworkAssignment`, `HomeworkSubmission`, `AIService.review_and_compare_homework()`
* **Verifies:** `REQ-HW-01`, `REQ-HW-02`, `NFR-REL-02`, `UC-06`
* **Steps:**
  1. Create a `HomeworkAssignment` ("Design a Library Loan System").
  2. Submit 3 different student `HomeworkSubmission` payloads of varying depth/completeness.
  3. Trigger `POST /api/v1/homework/<id>/analyze/`.
* **Expected Result:** Each `HomeworkSubmission` is updated with `score`, `strengths`, `improvements`, and `peer_standing`; `HomeworkAssignment.cohort_comparison_summary` contains `average_score`, `common_mistakes`, `standout_approaches`, and a comparative ranking table.

---

## 3. Requirements Traceability Matrix (RTM) — Lecture 02a Slide 19 Standard

Every requirement is traced end-to-end from the **Scope of Work (SoW)** through the **SRS**, **Use Cases**, **SDD Component**, **EDD Class**, and **STD Test Case**:

| SoW Deliverable | SRS Req ID | Requirement Summary | Use Case | SDD Component | EDD Class & Method | STD Test Case |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **D-09 (Phase 1)** | `REQ-ATT-01` | Create, activate & close lecture session | `UC-01` | `COMP-02` | `LectureSession.close_session()` | `TC-ATT-01` |
| **D-09 (Phase 1)** | `REQ-ATT-02` | 15s rotating HMAC QR token & 4-digit corner PIN | `UC-01` | `COMP-01` | `AttendanceTokenService.generate_token_and_pin()` | `TC-ATT-02` |
| **D-09 (Phase 1)** | `REQ-ATT-03` | 1-bucket sliding grace window (`t` & `t-1`) | `UC-01` | `COMP-01` | `AttendanceTokenService.verify_token_or_pin()` | `TC-ATT-03` |
| **D-09 (Phase 1)** | `REQ-ATT-04` | Smartphone scan-to-register check-in | `UC-01` | `COMP-02` | `AttendanceRegistrationService.register_attendance()` | `TC-ATT-04` |
| **D-09 (Phase 1)** | `REQ-ATT-05` | Duplicate & concurrency protection (`409`) | `UC-01` | `COMP-02` | `AttendanceRecord` (`UniqueConstraint`) | `TC-ATT-05` |
| **D-09 (Phase 1)** | `REQ-ATT-06` | Anti-buddy device lock (`403`) | `UC-01` | `COMP-02` | `AttendanceRegistrationService.register_attendance()` | `TC-ATT-06` |
| **D-09 (Phase 1)** | `REQ-ATT-07` | Online live roster & offline CSV/XLSX export | `UC-02` | `COMP-03` | `SpreadsheetExportService.export_session_csv/xlsx()` | `TC-ATT-07` |
| **D-09 (Phase 1)** | `REQ-COM-01` | Real-time (`LIVE`) & `OFFLINE` comments | `UC-03` | `COMP-04` | `Comment`, `ClassroomInteractionService.add_comment()` | `TC-COM-01` |
| **D-09 (Phase 1)** | `REQ-COM-02` | Atomic comment upvoting (`F()`) | `UC-03` | `COMP-04` | `ClassroomInteractionService.upvote_comment()` | `TC-COM-02` |
| **D-09 (Phase 1)** | `REQ-COM-03` | Lecturer comment resolve & pin | `UC-03` | `COMP-04` | `ClassroomInteractionService.toggle_comment_moderation()` | `TC-COM-03` |
| **D-09 (Phase 1)** | `REQ-POL-01` | Instant KISS poll creation | `UC-04` | `COMP-04` | `Poll`, `ClassroomInteractionService.create_poll()` | `TC-POL-01` |
| **D-09 (Phase 1)** | `REQ-POL-02` | Single-vote enforcement & atomic tally | `UC-04` | `COMP-04` | `PollVote`, `ClassroomInteractionService.cast_vote()` | `TC-POL-02` |
| **D-09 (Phase 1)** | `REQ-POL-03` | Live poll percentage aggregation | `UC-04` | `COMP-04` | `PollOption.percentage()` | `TC-POL-03` |
| **D-09 (Phase 2)** | `REQ-VID-01` | Lecture recording/transcript upload | `UC-05` | `COMP-05` | `LectureSession.video_transcript` | `TC-VID-01` |
| **D-09 (Phase 2)** | `REQ-VID-02` | Structured ML lecture video summary | `UC-05` | `COMP-05` | `AIService.summarize_lecture_video()` | `TC-VID-02` |
| **D-09 (Phase 2)** | `REQ-HW-01` | Homework assignment & student submission | `UC-06` | `COMP-05` | `HomeworkAssignment`, `HomeworkSubmission` | `TC-HW-01` |
| **D-09 (Phase 2)** | `REQ-HW-02` | Deep LLM homework review & cohort comparison | `UC-06` | `COMP-05` | `AIService.review_and_compare_homework()` | `TC-HW-02` |
