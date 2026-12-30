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

    class LessonMaterial {
        +int id
        +str name
        +str content_type
        +int size
        +bytes data
        +json pages
        +int page_count
        +int text_length
        +datetime uploaded_at
        +page_label(number) str
        +pages_without_text() list
    }

    class TutorConversation {
        +int id
        +str student_id
        +str browser_key_hash
        +uuid pending_request_id
        +datetime pending_since
        +uuid draft_id
        +datetime created_at
    }

    class TutorMessage {
        +int id
        +str role
        +uuid request_id
        +str body
        +str kind
        +json references
        +datetime created_at
    }

    class TutorDailyUsage {
        +int id
        +str student_id
        +date day
        +int count
    }

    class ConfusionSummary {
        +int id
        +str status
        +json topics
        +datetime created_at
        +datetime finished_at
    }

    class DocumentTextExtractor {
        +extract(ext, raw_bytes) ExtractedDocument
    }

    class LessonMaterialService {
        +add(session, uploaded_file) LessonMaterial
        +list_for(session, with_pages) QuerySet
        +get(session, material_id) LessonMaterial
        +remove(session, material_id) None
        +serialize(material, for_lecturer) dict
    }

    class TutorService {
        +ask(session, student_id, browser_key, request_id, body) TutorReply
        +draft(session, student_id, browser_key, request_id) TutorDraft
        +approve_draft(session, student_id, browser_key, draft_id, student_name, body, is_anonymous_to_peers) Comment
        +state(session, student_id, browser_key) dict
        +delete_chat(session, student_id, browser_key) None
        +delete_lesson_chats(locked_session) None
        +remaining_today(student_id) int
        +lock_lesson(session) LectureSession
        +serialize_message(message) dict
    }

    class LessonClosingService {
        +close(session) None
        +open(session) None
        +toggle(session) None
    }

    class GeminiClient {
        +get_client() Client
        +candidate_models() list
        +generate(contents, config, total_seconds, attempt_seconds, client) Response
        +generate_structured(contents, schema, total_seconds, attempt_seconds, system_instruction) BaseModel
        +upload_file(client, path, mime_type, timeout_seconds) File
        +delete_file(client, name, timeout_seconds) None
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
    LectureSession "1" *-- "0..*" LessonMaterial : has
    LectureSession "1" *-- "0..*" TutorConversation : hosts_chats
    TutorConversation "1" *-- "0..*" TutorMessage : contains
    LectureSession "1" *-- "0..*" ConfusionSummary : summarized_by

    LessonMaterialService ..> DocumentTextExtractor : extracts text
    LessonMaterialService ..> LessonMaterial : manages
    TutorService ..> TutorConversation : manages
    TutorService ..> TutorDailyUsage : reserves and refunds
    TutorService ..> LessonMaterial : reads pages
    TutorService ..> GeminiClient : calls
    TutorService ..> ClassroomInteractionService : posts approved question
    LessonClosingService ..> TutorService : deletes chats
    LessonClosingService ..> ConfusionSummary : creates
    LessonClosingService ..> GeminiClient : calls
    GeminiAIService ..> GeminiClient : calls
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

### 2.4 Daily Message Limit (Reserve and Refund)
Implemented in `TutorService`:
1. **Reserve** (before the AI call): `get_or_create` the `TutorDailyUsage` row of `(student_id, today)`, then run one conditional update, `filter(count__lt=TUTOR_DAILY_LIMIT).update(count=F('count') + 1)`. If no row was updated, raise `429 TUTOR_DAILY_LIMIT`. Parallel messages therefore cannot pass the limit (default 30, days in Israel time).
2. **Mark** the conversation busy with `pending_request_id` and `pending_since`. A second message gets `409 TUTOR_ANSWER_IN_PROGRESS`.
3. **Success:** save the question and the answer together and clear the mark. The reserved message stays counted.
4. **Refund** (`count - 1` on the day of `pending_since`) when the call or the save fails, when the student deletes the chat or the lesson closes while a message is pending, or when a mark is 60 seconds old and the same chat is visited or used again.

Before reserving, a slot is taken from a per-process semaphore (32 by default). If none is free, the reply is `503 TUTOR_BUSY` and nothing is counted. Sending a finished `request_id` again returns the saved answer with `200` and is not counted. Every transaction locks in the same order (lesson, conversation, daily usage), and no transaction is open while the AI is called.

### 2.5 Reference Checking
Implemented in `TutorService`:
1. The materials are numbered `FILE 1..n` by upload order, and each page is marked `[Page N]` or `[Slide N]`.
2. Gemini returns `answer`, `kind` (`LESSON`, `NOT_COVERED` or `CONVERSATION`) and `references` as `(file_number, page_number)` pairs.
3. A reference is kept only if the file number exists and that page has text. Repeats are removed and at most 5 are kept. References of the other two kinds are ignored.
4. A `LESSON` answer with no valid reference, or an empty answer, is asked for once more within the same 25 s limit. A second unusable reply gives `503 GEMINI_UNAVAILABLE` and the message is refunded.

### 2.6 Confusion Topic Checks
Implemented in `LessonClosingService`:
1. If fewer than 3 different students (`CONFUSION_MIN_STUDENTS`) sent messages, the summary is `NOT_ENOUGH` and the AI is not called. A lesson with no files and no messages gets no summary row.
2. Messages are sent as one JSON line each, with a shuffled label and the pages the tutor used. Recorded names and IDs are replaced in the messages and materials.
3. For each returned topic, code counts the different known labels and drops the topic if the title is empty, fewer than 3 students raised it, the title contains a recorded name or ID, contains a student label (unless the lesson material uses that word), or repeats 6 or more words in a row from a message (ignoring case, punctuation and vowel marks).
4. Page numbers are checked against the files (at most 5 per topic), titles are cut to 80 characters and topics are sorted by student count. If no topic remains, the status is `NOT_ENOUGH`.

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
    IntSvc->>DB: UPDATE Poll SET is_active=False, closed_at=now(),<br/>INSERT active Poll + PollOptions
    API-->>Lecturer: 201 Created

    Note over Student,API: Student sees options only, distribution bars hidden until vote
    Student->>API: POST /api/v1/polls/{poll_id}/vote/ {option_id}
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

### 3.5 Sequence Diagram 5: Asking the AI Tutor (`UC-08`)

```mermaid
sequenceDiagram
    autonumber
    actor Student as 📱 Student
    participant View as :tutor_message_view
    participant Tutor as :TutorService
    participant DB as :PostgreSQL16DB
    participant Client as :GeminiClient
    participant GeminiAPI as ✨ Google Gemini

    Student->>View: POST /api/v1/sessions/{code}/tutor/messages/<br/>{request_id, body} + signed cookies + CSRF token
    View->>View: Check lesson access from the student cookie
    View->>Tutor: ask(session, student_id, browser_key, request_id, body)
    rect rgb(235, 242, 250)
        Note over Tutor,DB: Short transaction 1 (reserve)
        Tutor->>DB: Lock lesson row, check open and has files
        Tutor->>DB: Lock or create TutorConversation
        Tutor->>Tutor: Take an answer slot
        Tutor->>DB: Reserve 1 message, set pending mark
    end
    Tutor->>Client: generate_structured(materials, history, question, TutorAnswerSchema)
    Client->>GeminiAPI: generate_content (time limit, fallback models)
    GeminiAPI-->>Client: {answer, kind, references}
    Client-->>Tutor: validated reply
    Tutor->>Tutor: Check references
    alt Usable reply
        rect rgb(235, 242, 250)
            Note over Tutor,DB: Short transaction 2 (save)
            Tutor->>DB: Lock lesson and conversation
            Tutor->>DB: INSERT student and tutor TutorMessage, clear pending mark
        end
        Tutor-->>View: TutorReply
        View-->>Student: 201 Created (answer, references, remaining_today)
    else AI failure, lesson closed or chat deleted
        Tutor->>DB: Refund the message if it is still reserved
        Tutor-->>View: error
        View-->>Student: 409 or 503 (RFC 9457)
    end
```

A resend of a finished `request_id` returns the saved answer in transaction 1, without an AI call (`200 OK`).

---

### 3.6 Sequence Diagram 6: Closing a Lesson and Building the Summary (`UC-08`)

```mermaid
sequenceDiagram
    autonumber
    actor Lecturer as 💻 Lecturer
    participant View as :toggle_session_status_view
    participant Closing as :LessonClosingService
    participant Tutor as :TutorService
    participant DB as :PostgreSQL16DB
    participant Thread as :BackgroundThread
    participant Client as :GeminiClient

    Lecturer->>View: POST /lecturer/sessions/{code}/toggle-status/
    View->>Closing: toggle(session)
    rect rgb(235, 242, 250)
        Note over Closing,DB: One transaction
        Closing->>Tutor: lock_lesson(session)
        Closing->>DB: Read files and messages
        Closing->>DB: INSERT ConfusionSummary (PENDING or NOT_ENOUGH)
        Closing->>Tutor: delete_lesson_chats(locked)
        Tutor->>DB: Refund pending messages, DELETE conversations
        Closing->>DB: Mark lesson CLOSED
    end
    opt Summary is PENDING
        Closing->>Thread: Start after commit with a labelled copy in memory
    end
    View-->>Lecturer: 302 Redirect to the lesson page
    opt Thread was started
        Thread->>Client: generate_structured(contents, ConfusionSummarySchema)
        Client-->>Thread: topics, or failure after 2 tries
        Thread->>Thread: Check topics
        Thread->>DB: UPDATE the PENDING row (READY, NOT_ENOUGH or FAILED)
    end
    Lecturer->>View: GET /api/v1/sessions/{code}/confusion-summaries/
```

---

### 3.7 Sequence Diagram 7: Drafting and Approving a Question (`UC-08`)

```mermaid
sequenceDiagram
    autonumber
    actor Student as 📱 Student
    participant View as :tutor_views
    participant Tutor as :TutorService
    participant DB as :PostgreSQL16DB
    participant Client as :GeminiClient
    participant IntSvc as :ClassroomInteractionService

    Student->>View: POST /api/v1/sessions/{code}/tutor/draft/ {request_id}
    View->>Tutor: draft(session, student_id, browser_key, request_id)
    Tutor->>DB: Transaction 1, reserve 1 message
    Tutor->>Client: generate_structured(recent chat, TutorDraftSchema)
    Client-->>Tutor: question
    Tutor->>DB: Transaction 2, save a new draft_id
    View-->>Student: 201 Created (draft_id, body, remaining_today)
    Note over Student: The student edits the text, or cancels without a request
    Student->>View: POST /api/v1/sessions/{code}/tutor/draft/approve/<br/>{draft_id, body, is_anonymous_to_peers, student_name}
    View->>Tutor: approve_draft(...)
    Tutor->>DB: Lock lesson and conversation, compare draft_id
    alt Lesson open and draft_id matches
        Tutor->>IntSvc: post_comment(category QUESTION)
        IntSvc->>DB: INSERT Comment
        Tutor->>DB: Clear draft_id
        View-->>Student: 201 Created (id)
    else Closed, used or replaced
        View-->>Student: 409 Conflict (RFC 9457)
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

### 4.2 Confusion Summary Lifecycle

```mermaid
stateDiagram-v2
    [*] --> PENDING : Lesson closed, 3 or more students sent messages
    [*] --> NOT_ENOUGH : Lesson closed with fewer than 3 students
    PENDING --> READY : At least one topic passes the checks
    PENDING --> NOT_ENOUGH : No topic passes the checks
    PENDING --> FAILED : AI failure or thread could not start
    READY --> [*]
    NOT_ENOUGH --> [*]
    FAILED --> [*]
```

A row that is still `PENDING` 5 minutes after it was created is shown as `FAILED` by the list endpoint. The stored value is not changed. Each closing adds a new row.

### 4.3 Message Reservation in a Tutor Conversation

```mermaid
stateDiagram-v2
    [*] --> Idle : Conversation created
    Idle --> Reserved : Message or draft request, count + 1
    Reserved --> Idle : Saved, message counted
    Reserved --> Idle : AI or save failure, refunded
    Reserved --> Expired : 60 seconds without a result
    Expired --> Idle : Next visit or request, refunded
    Reserved --> Deleted : Chat deleted or lesson closed, refunded
    Expired --> Deleted : Chat deleted or lesson closed, refunded
    Idle --> Deleted : Chat deleted or lesson closed
    Deleted --> [*]
```

`Idle` means `pending_request_id` is empty. `Expired` is not stored. It is a reserved conversation whose `pending_since` is at least 60 seconds old.

---

## 5. Production REST API Contract (`/api/v1/`)

All error responses strictly use **RFC 9457** `application/problem+json` (`type`, `title`, `status`, `detail`, `error_code`).

**Student identity:** student endpoints read the Student ID only from the signed cookie set by `identify/`, `checkin/` or the identification forms. A `student_id` or `author_id` in the payloads or parameters below is ignored, except by `identify/` and `checkin/`.

| Method & Path | Auth | Purpose | Request Payload / Params | Success Response | Error Responses |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `POST /api/v1/courses/<id>/roster/import/` | Lecturer | Upload `.csv`/`.xlsx` course roster (`Student ID`, `Full Name`) | Multipart `file` | `200 OK` (`{imported, updated}`) | `400` Bad columns, `403` Not owner |
| `GET /api/v1/sessions/<code>/live-state/` | Public (Token/Session) | Projector QR SVG, 4-digit PIN, countdown, roster counts, active poll, Q&A feed (each comment/reply carries `author_display` for the viewer and `public_author_display` for the projector); lecturer responses also include `draft_summary` and private `teaching_review` (strictly omitted for students) | None (student identity from cookie) | `200 OK` JSON | `404 Not Found` |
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
| `GET /api/v1/homework/<id>/my-review/` | Student | View own `0–100` score, qualitative paragraph & anonymized peer note | None (student identity from cookie) | `200 OK` (strictly isolated) | `404` Not found |

### 5.1 Lesson Materials, AI Tutor and Summary API

Paths start with `/api/v1/sessions/<code>/`. *Student* means a student with access to the lesson, identified only by the signed cookie. *Lecturer* means the signed-in course owner. Unlike the older endpoints, these keep Django CSRF protection, so requests that change data need the CSRF token. All can return `403 FORBIDDEN` (no access) and `404 NOT_FOUND` (lesson or file), which are not repeated below. `?portal=student` selects the student view in the lecturer's browser.

| Method & Path | Auth | Purpose | Request Payload / Params | Success Response | Other Error Responses |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `GET materials/` | Student / Lecturer | List lesson files (`pages_without_text` for the lecturer only) | `?portal=student` (optional) | `200 OK` (`{materials: [{id, name, size, page_count, download_url}]}`) | |
| `POST materials/` | Lecturer | Upload one `.pdf`/`.pptx` file | Multipart `file` | `201 Created` (file object) | `422 VALIDATION_ERROR` |
| `DELETE materials/<material_id>/` | Lecturer | Remove a file | None | `204 No Content` | |
| `GET materials/<material_id>/download/` | Student / Lecturer | Download the original file | `?portal=student` (optional) | `200 OK` attachment | |
| `GET tutor/` | Student | Load this browser's chat (sets the key cookie if missing) | None | `200 OK` (`{available, reason, remaining_today, answer_in_progress, messages}`), `reason` is `LESSON_CLOSED` or `NO_MATERIALS` | |
| `DELETE tutor/` | Student | Delete this browser's chat | None | `204 No Content` | |
| `POST tutor/messages/` | Student | Ask a question | `{request_id, body}` (body up to 2,000 characters) | `201 Created` (`{role, body, kind, references, remaining_today}`), `200 OK` for a finished `request_id` | `409 TUTOR_LESSON_CLOSED` / `TUTOR_NO_MATERIALS` / `TUTOR_ANSWER_IN_PROGRESS` / `CONFLICT` (chat deleted meanwhile), `422 VALIDATION_ERROR`, `429 TUTOR_DAILY_LIMIT`, `503 TUTOR_BUSY` / `GEMINI_UNAVAILABLE` |
| `POST tutor/draft/` | Student | Draft a question for the lecturer (counts as 1 message) | `{request_id}` | `201 Created` (`{draft_id, body, remaining_today}`) | `409 TUTOR_LESSON_CLOSED` / `TUTOR_ANSWER_IN_PROGRESS` / `CONFLICT`, `422` (no chat yet), `429 TUTOR_DAILY_LIMIT`, `503 TUTOR_BUSY` / `GEMINI_UNAVAILABLE` |
| `POST tutor/draft/approve/` | Student | Post the approved text to Q&A | `{draft_id, body, is_anonymous_to_peers, student_name}` | `201 Created` (`{id}`) | `409 TUTOR_LESSON_CLOSED` / `TUTOR_DRAFT_NOT_AVAILABLE`, `422 VALIDATION_ERROR` |
| `GET confusion-summaries/` | Lecturer | List summaries, newest first | None | `200 OK` (`{summaries: [{status, created_at, topics: [{title, student_count, pages: [{file, label}]}]}]}`) | |

`GET /api/v1/sessions/<code>/live-state/` also returns `tutor_available` (boolean). Closing a lesson with `POST /lecturer/sessions/<code>/toggle-status/` deletes its chats and starts the summary.

### 5.2 Web Routes (HTML, non-API)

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
