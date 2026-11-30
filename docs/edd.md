# Smart Class — Engineering Design Document (EDD)

**Project:** Smart Class — Web-Based Classroom Engagement & AI Assessment Tool
**Course:** Introduction to Software Engineering (OOP/OOD), Ariel University
**Standard Alignment:** Lecture 02a & Lecture 04a (Low-Level Class, Sequence, State & API Contracts)
**Document Role:** Assignment Ex2 To-Do #8 (*Low-Level Design — 1-to-1 With Implementation*)

---

## 1. Domain & Service Class Diagram (UML)

Every class, field, constraint, and service method below maps **1-to-1** to `classroom/models.py` and `classroom/services/` (Ex2 Principle: *"Only design what can be implemented"*).

```mermaid
classDiagram
    class LecturerUser {
        +int id
        +str username
        +str email
        +str password_hash
    }

    class Course {
        +int id
        +str code
        +str title
        +str semester
        +roster_count() int
        +completed_sessions() QuerySet
    }

    class CourseRosterEntry {
        +int id
        +str student_id
        +str full_name
        +str email
        +str added_via
    }

    class LectureSession {
        +int id
        +str session_code
        +str title
        +date session_date
        +str hmac_secret
        +str status
        +int late_cutoff_minutes
        +int photo_headcount
        +int photo_headcount_adjusted
        +json video_summary_draft
        +json video_summary_published
        +json teaching_review
        +str summary_status
        +effective_headcount() int
        +qr_vs_photo_gap() int
    }

    class AttendanceRecord {
        +int id
        +str student_id
        +str student_name
        +str status
        +str approval_status
        +bool not_on_roster
        +str check_in_method
        +str device_cookie_hash
        +datetime checked_in_at
    }

    class Comment {
        +int id
        +str student_id
        +str student_name
        +str category
        +str body
        +bool is_anonymous_to_peers
        +bool is_pinned
        +bool is_resolved
        +bool is_hidden
        +int upvotes
        +visible_author(for_lecturer) str
    }

    class CommentReply {
        +int id
        +str author_role
        +str author_id
        +str author_name
        +bool is_anonymous_to_peers
        +str body
        +datetime created_at
    }

    class Poll {
        +int id
        +str question
        +str preset_type
        +bool is_active
        +datetime created_at
        +datetime closed_at
    }

    class PollOption {
        +int id
        +str label
        +int vote_count
    }

    class PollVote {
        +int id
        +str student_id
        +datetime voted_at
    }

    class HomeworkAssignment {
        +int id
        +str title
        +str prompt
        +str attachment_name
        +int attachment_size
        +str attachment_extracted_text
        +datetime due_at
        +str analysis_status
        +json cohort_summary
        +bool results_published
        +is_past_due() bool
    }

    class HomeworkSubmission {
        +int id
        +str student_id
        +str student_name
        +str submission_type
        +str github_url
        +str code_content
        +int score
        +str qualitative_feedback
        +str anonymized_peer_insight
        +str fetch_error
    }

    class RosterService {
        +import_roster_file(course, uploaded_file) dict
        +find_by_student_id(course, student_id) CourseRosterEntry
        +upsert_entry(course, student_id, full_name, email) CourseRosterEntry
    }

    class AttendanceTokenService {
        +compute_bucket(timestamp) int
        +generate_token_and_pin(session, bucket) tuple
        +verify_token_or_pin(session, candidate, timestamp, extra_qr_grace) tuple
        +build_qr_svg(session, base_url) str
    }

    class AttendanceRegistrationService {
        +register_check_in(session, student_id, student_name, candidate, device_hash, timestamp, extra_qr_grace) AttendanceRecord
        +moderate_pending(record, approve, add_to_roster) AttendanceRecord
        +set_manual_status(session, student_id, student_name, status) AttendanceRecord
    }

    class PhotoHeadcountService {
        +count_students_from_bytes(session, image_bytes) int
        +adjust_headcount(session, adjusted_count) LectureSession
    }

    class SpreadsheetExportService {
        +export_session_csv(session) bytes
        +export_session_xlsx(session) bytes
        +export_course_matrix_csv(course) bytes
        +export_course_matrix_xlsx(course) bytes
    }

    class ClassroomInteractionService {
        +post_comment(session, student_id, student_name, category, body, anon) Comment
        +post_reply(comment, role, author_id, author_name, body, anon) CommentReply
        +upvote_comment(comment_id) int
        +toggle_resolve(comment) Comment
        +launch_poll(session, preset_type, question, options) Poll
        +cast_vote(poll, option_id, student_id) dict
    }

    class GitHubRepoService {
        +fetch_public_repo_sources(github_url, max_bytes) str
    }

    class GeminiAIService {
        +generate_session_summary_draft(session, transcript_text, media_file) dict
        +publish_session_summary(session, edited_draft) LectureSession
        +delete_session_summary(session) LectureSession
        +run_batch_homework_review(assignment) HomeworkAssignment
    }

    LecturerUser "1" *-- "0..*" Course : owns
    Course "1" *-- "0..*" CourseRosterEntry : enrolls
    Course "1" *-- "0..*" LectureSession : hosts
    Course "1" *-- "0..*" HomeworkAssignment : assigns
    LectureSession "1" *-- "0..*" AttendanceRecord : tracks
    CourseRosterEntry "0..1" -- "0..*" AttendanceRecord : matches_by_id
    LectureSession "1" *-- "0..*" Comment : receives
    Comment "1" *-- "0..*" CommentReply : threads
    LectureSession "1" *-- "0..*" Poll : runs
    Poll "1" *-- "2..5" PollOption : offers
    Poll "1" *-- "0..*" PollVote : logs
    PollOption "1" *-- "0..*" PollVote : receives
    HomeworkAssignment "1" *-- "0..*" HomeworkSubmission : collects

    AttendanceRegistrationService ..> AttendanceTokenService : verifies
    AttendanceRegistrationService ..> RosterService : matches ID
    AttendanceRegistrationService ..> AttendanceRecord : persists
    PhotoHeadcountService ..> LectureSession : updates headcount
    SpreadsheetExportService ..> AttendanceRecord : aggregates
    ClassroomInteractionService ..> Comment : manages
    ClassroomInteractionService ..> Poll : manages
    GeminiAIService ..> GitHubRepoService : fetches repos
    GeminiAIService ..> LectureSession : drafts summary
    GeminiAIService ..> HomeworkSubmission : scores 0-100
```

---

## 2. Core Algorithms & Concurrency Guards

### 2.1 Stateless 15s Rotating QR Token & Corner 4-Digit PIN
Implemented in `AttendanceTokenService`:
1. **Epoch Time Bucketing:** Given Unix timestamp $T$, bucket index is:
   $$B(T) = \lfloor T / 15 \rfloor$$
2. **Deterministic HMAC-SHA256 Derivation:**
   $$D_B = \text{HMAC-SHA256}(\text{key}=\text{session.hmac\_secret},\ \text{msg}=\text{session.session\_code} \mathbin{\Vert} \text{":"} \mathbin{\Vert} B)$$
   - **QR URL Token (`12 hex chars`):** $\text{token}_B = D_B[0..11]$ embedded in `/attend/<session_code>/?t=<token>`.
   - **Corner 4-Digit PIN (`4 digits`):** $\text{pin}_B = (\text{int}(D_B[12..19], 16) \bmod 10000)\text{ zero-padded to 4 digits}$.
3. **1-Bucket Sliding Grace Window (`30s` total):**
   `verify_token_or_pin(session, candidate, now)` checks $B_{\text{curr}} = B(\text{now})$ and $B_{\text{prev}} = B_{\text{curr}} - 1$:
   - Uses `hmac.compare_digest` to prevent timing attacks.
   - Matches token -> valid (`check_in_method = 'QR_SCAN'`).
   - Matches PIN -> valid (`check_in_method = 'MANUAL_PIN'`).
    - Otherwise -> raises `TokenExpiredError` (`HTTP 401 Unauthorized`).
4. **Extra QR Grace for Students Without Saved Identity (`45s` total):** `verify_token_or_pin(..., extra_qr_grace=True)` additionally checks $B_{\text{curr}} - 2$ for the QR token only (the PIN keeps the `30s` window). `api_checkin` sets `extra_qr_grace` when any of the following holds: the request body has `first_time_login`, the browser has no saved identity cookies (`smartclass_student_id` + `smartclass_student_name`), or the signed `smartclass_first_qr` cookie (value `<session_code>:<token>`, `max_age=120s`, set by `student_portal_view` when `/attend/<code>/?t=<token>` is opened without saved identity) matches the submitted token. The cookie is deleted after a successful check-in. This gives a first-time student time to type their Student ID + Full Name and click *Save ID* after scanning.

### 2.2 PostgreSQL Concurrency & Constraint Protection
- **Roster Matching & Duplicate Attendance (`AttendanceRegistrationService`):**
  - Inside `transaction.atomic()`, validates cookie lock, resolves `CourseRosterEntry` by `student_id` (`approval_status='APPROVED'` if present else `'PENDING'`, `not_on_roster=True`), calculates `PRESENT` vs. `LATE` from `late_cutoff_minutes`, and executes `AttendanceRecord.objects.create(...)`.
  - Protected by `UniqueConstraint(fields=['session', 'student_id'])`; parallel retries raise `IntegrityError` -> **RFC 9457 `409 Conflict`**.
- **Blind Sequential Poll Voting (`ClassroomInteractionService`):**
  - Inside `transaction.atomic()`, inserts `PollVote` (`UniqueConstraint(fields=['poll', 'student_id'])`) and increments `PollOption.vote_count = F('vote_count') + 1`.
  - Pre-vote student payloads omit `vote_count` and percentages until `PollVote` exists for that `student_id` or `poll.is_active == False`.
- **Atomic Q&A Upvotes:**
  - Executes `Comment.objects.filter(pk=comment_id).update(upvotes=F('upvotes') + 1)` directly in PostgreSQL (`UPDATE ... SET upvotes = upvotes + 1`).

### 2.3 Local Photo Headcount Algorithm & Zero-Retention Contract
Implemented in `PhotoHeadcountService.count_students_from_bytes(session, image_bytes)`:
1. Decodes `image_bytes` into a NumPy BGR array with `cv2.imdecode(..., cv2.IMREAD_COLOR)` (zero temp file saved on disk).
2. Runs letterbox resize + normalized float32 tensor forward pass on singleton **ONNX Runtime** session (`YOLOv8n` / `YOLO11n` `.onnx`), filters predictions to COCO class `0` (`person`) with NMS IoU/confidence thresholds calibrated during the To-Do #10 container spike.
3. Saves *only* `session.photo_headcount = detected_count` and `photo_counted_at = now()`, deletes NumPy arrays in function scope, and returns `{detected_count, qr_count, gap}` to the lecturer UI.

---

## 3. Low-Level UML Sequence Diagrams

### 3.1 Sequence Diagram 1: Check-In, Roster Lookup, Pending Queue & Photo Headcount (`UC-02`)

```mermaid
sequenceDiagram
    autonumber
    actor Student as 📱 Student
    actor Lecturer as 💻 Lecturer
    participant View as :AttendanceController
    participant RegSvc as :AttendanceRegistrationService
    participant TokSvc as :AttendanceTokenService
    participant RosterSvc as :RosterService
    participant PhotoSvc as :PhotoHeadcountService
    participant DB as :PostgreSQL16DB

    Student->>View: POST /api/v1/sessions/{code}/checkin/<br/>{student_id, student_name, token_or_pin, first_time_login} + Cookie
    activate View
    View->>RegSvc: register_check_in(session, id, name, token, device_hash)
    activate RegSvc
    RegSvc->>TokSvc: verify_token_or_pin(session, candidate, now)
    TokSvc-->>RegSvc: valid (QR_SCAN | MANUAL_PIN) | invalid (401)
    RegSvc->>RosterSvc: find_by_student_id(session.course, student_id)
    RosterSvc->>DB: SELECT CourseRosterEntry WHERE course_id=$1 AND student_id=$2
    DB-->>RosterSvc: entry | None
    alt On Roster
        RegSvc->>DB: INSERT AttendanceRecord (APPROVED, not_on_roster=False, PRESENT|LATE)
    else Not on Roster
        RegSvc->>DB: INSERT AttendanceRecord (PENDING, not_on_roster=True, PRESENT|LATE)
    end
    DB-->>RegSvc: record (or IntegrityError -> 409 Conflict)
    RegSvc-->>View: record
    deactivate RegSvc
    View-->>Student: 201 Created + Set Signed Device Cookie
    deactivate View

    Lecturer->>View: POST /api/v1/sessions/{code}/photo-headcount/ (multipart image)
    activate View
    View->>PhotoSvc: count_students_from_bytes(session, raw_bytes)
    activate PhotoSvc
    PhotoSvc->>PhotoSvc: OpenCV decode + ONNX YOLO CPU inference -> count<br/>(Immediately discard raw image buffers)
    PhotoSvc->>DB: UPDATE LectureSession SET photo_headcount=count, photo_counted_at=now()
    DB-->>PhotoSvc: updated session
    PhotoSvc-->>View: {detected_count, qr_count, gap}
    deactivate PhotoSvc
    View-->>Lecturer: 200 OK (Headcount & QR vs Photo Gap)
    deactivate View
```

---

### 3.2 Sequence Diagram 2: Dual-Scope Spreadsheet Export (`UC-03`)

```mermaid
sequenceDiagram
    autonumber
    actor Lecturer as 💻 Lecturer
    participant View as :ExportController
    participant ExpSvc as :SpreadsheetExportService
    participant DB as :PostgreSQL16DB

    Lecturer->>View: GET /api/v1/courses/{id}/export-matrix/xlsx/<br/>(or /api/v1/sessions/{code}/export/xlsx/)
    activate View
    View->>ExpSvc: export_course_matrix_xlsx(course) / export_session_xlsx(session)
    activate ExpSvc
    ExpSvc->>DB: SELECT CourseRosterEntry & AttendanceRecord WHERE approval_status != 'REJECTED'
    DB-->>ExpSvc: enrolled[], records[]
    ExpSvc->>ExpSvc: Build sheet in RAM (io.BytesIO):<br/>1. Flag PENDING (Not on Roster) visibly<br/>2. Exclude REJECTED rows<br/>3. Append Session Summary + Photo Headcount + QR Gap
    ExpSvc-->>View: bytes
    deactivate ExpSvc
    View-->>Lecturer: 200 OK (Content-Disposition: attachment)
    deactivate View
```

---

### 3.3 Sequence Diagram 3: Blind Sequential Polling & Tagged Q&A (`UC-04` & `UC-05`)

```mermaid
sequenceDiagram
    autonumber
    actor Lecturer as 💻 Lecturer
    actor Student as 📱 Student
    participant API as :InteractionAPIController
    participant IntSvc as :ClassroomInteractionService
    participant DB as :PostgreSQL16DB

    Lecturer->>API: POST /api/v1/sessions/{code}/polls/<br/>{preset_type: "UNDERSTANDING" | "CUSTOM", question, options}
    API->>IntSvc: launch_poll(...)
    IntSvc->>DB: UPDATE Poll SET is_active=False, closed_at=now();<br/>INSERT active Poll + PollOptions
    API-->>Lecturer: 201 Created

    Note over Student,API: Student sees options only; distribution bars hidden until vote
    Student->>API: POST /api/v1/polls/{poll_id}/vote/ {student_id, option_id}
    API->>IntSvc: cast_vote(poll, option_id, student_id)
    IntSvc->>DB: Atomic: INSERT PollVote (Unique: poll_id, student_id) & option.vote_count += 1
    alt Duplicate vote
        DB-->>IntSvc: IntegrityError -> 409 Conflict
        API-->>Student: 409 Conflict (RFC 9457)
    else First vote committed
        API-->>Student: 201 Created (Unlocks option counts & %)
    end
```

---

### 3.4 Sequence Diagram 4: Gemini Draft/Publish Summary & Batch `0–100` Homework Review (`UC-06` & `UC-07`)

```mermaid
sequenceDiagram
    autonumber
    actor Lecturer as 💻 Lecturer
    participant API as :AIController
    participant GitSvc as :GitHubRepoService
    participant GeminiSvc as :GeminiAIService
    participant GeminiAPI as ✨ Google Gemini (3.5 Flash-Lite default + fallbacks)
    participant DB as :PostgreSQL16DB

    Lecturer->>API: POST /api/v1/sessions/{code}/summary/draft/ (transcript or audio/video)
    API->>GeminiSvc: generate_session_summary_draft(session, ...)
    GeminiSvc->>GeminiAPI: generate_content (4-Part Student Summary + Private Teaching Review Prompt)
    GeminiAPI-->>GeminiSvc: Student Summary (Exec, Concepts, Timeline, Actions) + teaching_review (Assessment, Strengths, Improvements, Recommendations)
    GeminiSvc->>GeminiSvc: Delete temporary audio/video upload immediately
    GeminiSvc->>DB: SAVE video_summary_draft, teaching_review, summary_status='DRAFT'
    API-->>Lecturer: 200 OK (Editable Student Draft + Private Teaching Review)

    Lecturer->>API: POST /api/v1/homework/{assignment_id}/analyze/
    API->>GeminiSvc: run_batch_homework_review(assignment)
    GeminiSvc->>DB: SELECT HomeworkSubmission[]
    loop For each GITHUB_URL submission
        GeminiSvc->>GitSvc: fetch_public_repo_sources(github_url)
        GitSvc-->>GeminiSvc: Filtered source text (or fetch_error recorded)
    end
    GeminiSvc->>GeminiAPI: Batch Comparative Prompt (All cohort submissions + rubric)
    alt Gemini API Succeeds
        GeminiAPI-->>GeminiSvc: JSON array [{student_id, score: 0..100, qualitative_feedback, anonymized_peer_insight}] + cohort_summary
        GeminiSvc->>DB: Atomic UPDATE HomeworkSubmission & HomeworkAssignment
        API-->>Lecturer: 200 OK (Unmasked Cohort Matrix)
    else Gemini API Timeout / Failure
        GeminiSvc-->>API: Raise GeminiUnavailableError (no synthetic fallback)
        API-->>Lecturer: 503 Service Unavailable (RFC 9457 Retryable Problem Details)
    end
```

---

## 4. State Machine Diagrams

### 4.1 Lecture Session, Token Window & Summary Lifecycle

```mermaid
stateDiagram-v2
    [*] --> ActiveSession : Lecturer opens session

    state ActiveSession {
        [*] --> Bucket_T : Every 15s (bucket = floor(epoch/15))
        Bucket_T --> GraceWindow_T_Minus_1 : 15s elapsed (New QR projected)
        GraceWindow_T_Minus_1 --> ExpiredToken : 30s elapsed
        GraceWindow_T_Minus_1 --> QRExtraGrace_T_Minus_2 : 30s elapsed (QR only, no saved identity)
        QRExtraGrace_T_Minus_2 --> ExpiredToken : 45s elapsed
    }

    ActiveSession --> ClosedSession : Lecturer closes session<br/>[Q&A switches LIVE -> OFFLINE]
    ClosedSession --> ActiveSession : Lecturer reopens session

    state SummaryFlow {
        [*] --> NONE
        NONE --> DRAFT : Gemini generates 4-part summary + private teaching_review
        DRAFT --> PUBLISHED : Lecturer reviews & publishes student summary
        DRAFT --> NONE : Lecturer deletes summary
        PUBLISHED --> NONE : Lecturer deletes summary
    }
```

---

## 5. Production REST API Contract (`/api/v1/`)

All error responses strictly use **RFC 9457** `application/problem+json` (`type`, `title`, `status`, `detail`, `error_code`).

| Method & Path | Auth | Purpose | Request Payload / Params | Success Response | Error Responses |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `POST /api/v1/courses/<id>/roster/import/` | Lecturer | Upload `.csv`/`.xlsx` course roster (`Student ID`, `Full Name`) | Multipart `file` | `200 OK` (`{imported, updated}`) | `400` Bad columns, `403` Not owner |
| `GET /api/v1/sessions/<code>/live-state/` | Public (Token/Session) | Projector QR SVG, 4-digit PIN, countdown, roster counts, active poll, Q&A feed (each comment/reply carries `author_display` for the viewer and `public_author_display` for the projector); lecturer responses also include `draft_summary` and private `teaching_review` (strictly omitted for students) | `?student_id=<opt>` | `200 OK` JSON | `404 Not Found` |
| `POST /api/v1/sessions/<code>/identify/` | Student (ID+Name) | Validate Israeli ID + Full Name, return roster access status and set signed identity cookies (empty body clears them) | `{student_id, student_name}` | `200 OK` (`{allowed, status, message}`) | `422` Invalid ID/name |
| `POST /api/v1/sessions/<code>/checkin/` | Student (ID+Name) | Register check-in via 15s QR token or 4-digit PIN (QR gets `45s` when no saved identity) | `{student_id, student_name, token, first_time_login}` | `201 Created` (sets device cookie) | `401` Expired token, `409` Device lock / Duplicate / Closed |
| `POST /api/v1/sessions/<code>/photo-headcount/` | Lecturer | Count people from 1 classroom photo (local OpenCV+YOLO) & discard photo | Multipart `photo` (or JSON `adjusted_count`) | `200 OK` (`{photo_headcount, gap}`) | `422` Unreadable image, `403` Forbidden |
| `PATCH /api/v1/attendance/<record_id>/moderate/` | Lecturer | Approve/Reject `Pending` student or manually set `PRESENT`/`LATE`/`ABSENT` | `{action, status, add_to_roster}` | `200 OK` JSON | `403` Forbidden, `404` Not found |
| `GET /api/v1/sessions/<code>/export/<csv\|xlsx>/` | Lecturer | Download single-lecture CSV (UTF-8-BOM) or `.xlsx` sheet + summary block | None | `200 OK` file attachment | `403` Forbidden, `404` Not found |
| `GET /api/v1/courses/<id>/export-matrix/<csv\|xlsx>/` | Lecturer | Download full-course cumulative matrix + attendance `%` | None | `200 OK` file attachment | `403` Forbidden, `404` Not found |
| `POST /api/v1/sessions/<code>/comments/` | Student (ID+Name) | Post tagged `QUESTION` or `SUGGESTION` (live or offline, optional peer anonymity) | `{student_id, student_name, category, body, is_anonymous_to_peers}` | `201 Created` | `422` Empty body |
| `POST /api/v1/comments/<id>/replies/` | Student / Lecturer | Post 1-level reply to a Q&A thread | `{author_id, author_name, body, is_anonymous_to_peers}` | `201 Created` | `404` Not found, `422` Empty |
| `POST /api/v1/comments/<id>/upvote/` | Student (ID+Name) | Atomically increment Q&A upvote counter (one upvote per student via `CommentUpvote`) | `{student_id}` | `200 OK` (`{upvotes}`) | `404` Not found |
| `PATCH /api/v1/comments/<id>/moderate/` | Lecturer | Toggle `is_resolved`, `is_pinned`, or `is_hidden` | `{action}` | `200 OK` JSON | `403` Forbidden |
| `POST /api/v1/sessions/<code>/polls/` | Lecturer | Launch preset or custom survey poll (closes any prior active poll) | `{preset_type, question, options[]}` | `201 Created` | `403`, `422` Invalid option count |
| `POST /api/v1/polls/<id>/vote/` | Student (ID+Name) | Cast single vote and unlock live option breakdown | `{student_id, option_id}` | `201 Created` (percentages) | `409` Already voted / Closed |
| `POST /api/v1/sessions/<code>/summary/draft/` | Lecturer | Generate editable 4-section student draft summary + private lecturer `teaching_review` via Gemini (default `gemini-3.5-flash-lite`, with fallback models) | Text/file (`.vtt/.srt/.txt/.mp4/.m4a/.mp3`) | `200 OK` (`{summary_status: "DRAFT", video_summary_draft, teaching_review}`) | `422`, `503` Gemini unavailable |
| `POST /api/v1/sessions/<code>/summary/publish/` | Lecturer | Save lecturer edits and publish only the 4-part student summary (keeps `teaching_review` lecturer-only) | `{video_summary_draft}` | `200 OK` (`{summary_status: "PUBLISHED", video_summary_published}`) | `403`, `400` No draft |
| `POST /api/v1/homework/<id>/submit/` | Student (ID+Name) | Submit public GitHub repo URL or code/file upload | `{student_id, student_name, github_url \| code_content}` | `201 Created` | `422` Missing URL/content |
| `POST /api/v1/homework/<id>/analyze/` | Lecturer | Trigger batch comparative Gemini grading (`0–100`) & peer insights (auto-derived 100-point rubric when none is given; shared class-wide mistakes called out) | None | `200 OK` (unmasked cohort matrix) | `403`, `503` Gemini unavailable |
| `GET /api/v1/courses/<id>/roster/` · `PATCH/DELETE /api/v1/courses/<id>/roster/<entry_id>/` · `POST /api/v1/courses/<id>/roster/clear/` | Lecturer | List, add, edit, delete roster entries or clear the roster (ID edit/delete cascades to attendance, homework, comments, replies, upvotes, votes) | `{student_id, full_name}` | `200 OK` / `201 Created` | `403`, `404`, `422` Invalid ID |
| `POST /api/v1/sessions/<code>/attendance/manual/` | Lecturer | Manually mark a student `PRESENT`/`LATE`/`ABSENT` | `{student_id, student_name, status}` | `200 OK` | `403`, `422` |
| `POST /api/v1/polls/<id>/close/` · `POST /api/v1/polls/<id>/launch/` · `POST /api/v1/polls/<id>/delete/` | Lecturer | Close an active poll, launch a prepared (pre-class) poll, or delete a poll | None | `200 OK` | `403`, `404` |
| `POST /api/v1/sessions/<code>/summary/delete/` | Lecturer | Delete the draft/published student summary and private `teaching_review` | None | `200 OK` (`{deleted: true, summary_status: "NONE"}`) | `403`, `404` |
| `POST /api/v1/homework/<id>/delete-submission/` | Student (ID+Name) | Delete own submission (before deadline) so it can be resubmitted | `{student_id}` | `200 OK` | `403` Past due / not enrolled, `404` |

### 5.1 Web Routes (HTML, non-API)

| Route | Audience | Purpose |
| :--- | :--- | :--- |
| `/accounts/login/`, `/accounts/logout/`, `/accounts/register/` | Lecturer | Login/logout; `register` returns `403` (accounts are admin-provisioned) |
| `/management-dashboard/` | Administrator | Django admin (relocated from `/admin/`) |
| `/lecturer/`, `/lecturer/courses/<id>/` (+ `delete/`, `sessions/create/`, `homework/create/`) | Lecturer | Dashboard, course/roster, session & homework creation |
| `/lecturer/sessions/<code>/` (+ `toggle-status/`, `late-cutoff/`, `delete/`), `/session/<code>/projector/` | Lecturer | Session control center and projector view |
| `/lecturer/homework/<id>/` (+ `attachment/`, `edit/`, `delete/`) | Lecturer | Cohort matrix, attachment replace, edit/delete assignment (future-only deadline) |
| `/student/`, `/student/courses/<id>/` | Student | Two-level Student Hub (courses → lessons & homework) |
| `/attend/<code>/?t=<token>`, `/s/<code>/` | Student | Session portal (QR landing / manual PIN) |
| `/homework/<id>/student/`, `/homework/<id>/attachment/` | Student | Homework submission page and assignment document |
| `/healthz/` | Ops | Liveness + DB check |
| `GET /api/v1/homework/<id>/my-review/` | Student | View own `0–100` score, qualitative paragraph & anonymized peer note | `?student_id=<id>` | `200 OK` (strictly isolated) | `404` Not found |
