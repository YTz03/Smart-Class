# Engineering Design Document (EDD): Low-Level Class & Sequence Diagrams (To-Do #7)

**Project:** SmartClass — Web-Based Teaching & AI Learning Tool  
**Standard:** Lecture 02a EDD Standard (Slides 13–17) & Lecture 04a Concurrency/API Standard  
**Traces To:** [`docs/srs.md`](./srs.md), [`docs/sdd.md`](./sdd.md)  

---

## 1. Low-Level UML Class Diagram (Domain Models & Service Classes)

In strict compliance with Ex2 Guideline #2 (*"You should only design what can be implemented"*) and To-Do #7 & #8, every class, attribute, method, and association below maps **1-to-1** to the Python classes in `classroom/models.py` and `classroom/services.py` and is directly verified by the test suite in [`docs/stp-std.md`](./stp-std.md).

```mermaid
classDiagram
    %% Domain Entity Models (classroom/models.py)
    class Course {
        +int id
        +String code
        +String name
        +String lecturer_name
        +DateTime created_at
        +__str__() String
    }

    class LectureSession {
        +int id
        +int course_id
        +String title
        +String session_code
        +String secret_seed
        +bool is_active
        +String video_transcript
        +JSON video_summary
        +DateTime created_at
        +close_session() void
        +reopen_session() void
    }

    class AttendanceRecord {
        +int id
        +int session_id
        +String student_id
        +String student_name
        +String verification_method
        +String device_lock_hash
        +DateTime checked_in_at
        %% DB Constraint: UniqueConstraint(session, student_id)
    }

    class Comment {
        +int id
        +int session_id
        +String student_id
        +String student_name
        +String content
        +bool is_live
        +int upvotes
        +bool is_pinned
        +bool is_resolved
        +DateTime created_at
    }

    class Poll {
        +int id
        +int session_id
        +String question
        +bool is_active
        +DateTime created_at
        +total_votes() int
    }

    class PollOption {
        +int id
        +int poll_id
        +String text
        +int vote_count
        +percentage(total: int) float
    }

    class PollVote {
        +int id
        +int poll_id
        +int option_id
        +String student_id
        +DateTime voted_at
        %% DB Constraint: UniqueConstraint(poll, student_id)
    }

    class HomeworkAssignment {
        +int id
        +int course_id
        +String title
        +String description
        +JSON cohort_comparison_summary
        +DateTime created_at
    }

    class HomeworkSubmission {
        +int id
        +int assignment_id
        +String student_id
        +String student_name
        +String content
        +int score
        +JSON ai_review_json
        +DateTime submitted_at
        %% DB Constraint: UniqueConstraint(assignment, student_id)
    }

    %% Service Classes (classroom/services.py)
    class AttendanceTokenService {
        +int INTERVAL_SECONDS = 15
        +get_time_bucket(timestamp: float) int
        +generate_token_and_pin(session: LectureSession, bucket: int) Tuple~String, String~
        +get_current_qr_payload(session: LectureSession, base_url: String) Dict
        +verify_token_or_pin(session: LectureSession, candidate: String, now: float) Tuple~bool, String~
        +generate_qr_svg(url: String) String
    }

    class AttendanceRegistrationService {
        +register_attendance(session: LectureSession, student_id: String, student_name: String, token_or_pin: String, device_cookie_student_id: String, now: float) AttendanceRecord
    }

    class SpreadsheetExportService {
        +export_session_csv(session: LectureSession) bytes
        +export_session_xlsx(session: LectureSession) bytes
    }

    class ClassroomInteractionService {
        +add_comment(session: LectureSession, student_id: String, student_name: String, content: String) Comment
        +upvote_comment(comment_id: int) Comment
        +toggle_comment_moderation(comment_id: int, action: String) Comment
        +create_poll(session: LectureSession, question: String, options_list: List~String~) Poll
        +cast_vote(poll: Poll, option_id: int, student_id: String) PollVote
    }

    class AIService {
        +summarize_lecture_video(session: LectureSession, transcript: String) Dict
        +review_and_compare_homework(assignment: HomeworkAssignment) Dict
    }

    %% Relationships & Multiplicities
    Course "1" *-- "0..*" LectureSession : contains
    Course "1" *-- "0..*" HomeworkAssignment : assigns
    LectureSession "1" *-- "0..*" AttendanceRecord : records
    LectureSession "1" *-- "0..*" Comment : receives
    LectureSession "1" *-- "0..*" Poll : runs
    Poll "1" *-- "2..*" PollOption : offers
    Poll "1" *-- "0..*" PollVote : logs
    PollOption "1" <-- "0..*" PollVote : increments
    HomeworkAssignment "1" *-- "0..*" HomeworkSubmission : collects

    AttendanceRegistrationService ..> AttendanceTokenService : uses
    AttendanceRegistrationService ..> AttendanceRecord : creates
    SpreadsheetExportService ..> AttendanceRecord : reads
    ClassroomInteractionService ..> Comment : manages
    ClassroomInteractionService ..> Poll : manages
    AIService ..> LectureSession : updates summary
    AIService ..> HomeworkSubmission : evaluates & compares
```

---

## 2. Core Algorithms & Concurrency Design

### 2.1 Stateless 15-Second Rotating QR Token + Corner 4-Digit PIN + Grace Window
Implemented in `AttendanceTokenService`:
1. **Time Bucketing:** Given Unix timestamp $T$, the 15-second bucket index is:
   $$B(T) = \lfloor T / 15 \rfloor$$
2. **Deterministic HMAC Derivation:**
   $$D_B = \text{HMAC-SHA256}(\text{key}=\text{session.secret\_seed},\ \text{msg}=\text{session.session\_code} \mathbin{\Vert} \text{":"} \mathbin{\Vert} B)$$
   * **QR Embedded Token (`12 hex chars`):** $\text{token}_B = D_B[0..11]$
   * **Corner Fallback PIN (`4 digits`):** $\text{pin}_B = (\text{int}(D_B[12..19], 16) \bmod 10000)\text{ zero-padded to 4 digits}$
3. **1-Bucket Sliding Grace Window Verification:**
   When a check-in request arrives at timestamp $T_{\text{now}}$, `verify_token_or_pin` checks candidate $C$ against $B_{\text{curr}} = B(T_{\text{now}})$ **and** $B_{\text{prev}} = B(T_{\text{now}}) - 1$:
   * If $C \in \{\text{token}_{B_{\text{curr}}}, \text{token}_{B_{\text{prev}}}\} \implies$ Valid (`method = 'QR_SCAN'`).
   * If $C \in \{\text{pin}_{B_{\text{curr}}}, \text{pin}_{B_{\text{prev}}}\} \implies$ Valid (`method = 'MANUAL_PIN'`).
   * Otherwise $\implies$ Reject (`HTTP 403 Forbidden: Attendance Token Expired`).

### 2.2 Concurrency & Race-Condition Protection (Lecture 04a Slide 10)
* **Attendance Check-In (`AttendanceRegistrationService`):**
  * Relies on the database-enforced `UniqueConstraint(fields=['session', 'student_id'], name='unique_session_student_attendance')` inside `transaction.atomic()`.
  * If two parallel requests for the same `(session, student_id)` arrive simultaneously, the database commits the first and raises `IntegrityError` on the second, which is translated into an **RFC 9457 `409 Conflict`** response.
* **Poll Voting (`ClassroomInteractionService.cast_vote`):**
  * Executes `PollVote.objects.create(poll=poll, option=option, student_id=student_id)` followed by `PollOption.objects.filter(pk=option.pk).update(vote_count=F('vote_count') + 1)` inside a single `transaction.atomic()` block.
* **Comment Upvoting (`ClassroomInteractionService.upvote_comment`):**
  * Executes `Comment.objects.filter(pk=comment_id).update(upvotes=F('upvotes') + 1)` at the SQL level (`UPDATE classroom_comment SET upvotes = upvotes + 1 WHERE id = $1`), completely eliminating read-modify-write race conditions.

---

## 3. Low-Level UML Sequence Diagrams

### 3.1 Sequence Diagram 1: Scan-to-Register Automatic Attendance (`UC-01`)

```mermaid
sequenceDiagram
    autonumber
    actor Student as 📱 Student Phone
    participant View as :CheckInAPIController
    participant RegSvc as :AttendanceRegistrationService
    participant TokSvc as :AttendanceTokenService
    participant DB as :PostgreSQL16DB

    Student->>View: POST /api/v1/sessions/{code}/checkin/<br/>{student_id, student_name, token} + Cookie
    activate View
    View->>RegSvc: register_attendance(session, student_id, name, token, cookie_id)
    activate RegSvc

    alt Session is closed (session.is_active == False)
        RegSvc-->>View: Raise SessionClosedError
        View-->>Student: 409 Conflict (RFC 9457: Session Closed)
    else Device cookie bound to different student_id
        RegSvc-->>View: Raise DeviceLockedError
        View-->>Student: 403 Forbidden (RFC 9457: Device Locked)
    else Session active & device allowed
        RegSvc->>TokSvc: verify_token_or_pin(session, token, now)
        activate TokSvc
        TokSvc-->>RegSvc: (is_valid, method="QR_SCAN"|"MANUAL_PIN")
        deactivate TokSvc

        alt Token expired (> 30s old / invalid)
            RegSvc-->>View: Raise TokenExpiredError
            View-->>Student: 403 Forbidden (RFC 9457: Token Expired)
        else Token valid (matches bucket t or t-1)
            RegSvc->>DB: INSERT INTO classroom_attendancerecord<br/>(UniqueConstraint: session_id, student_id)
            activate DB
            alt UniqueConstraint Violation (Already Checked In)
                DB-->>RegSvc: IntegrityError
                RegSvc-->>View: Raise DuplicateCheckInError
                View-->>Student: 409 Conflict (RFC 9457: Already Checked In)
            else Insert Succeeded
                DB-->>RegSvc: record (id, checked_in_at)
                deactivate DB
                RegSvc-->>View: record
                View-->>Student: 201 Created + Set Signed Device Cookie
            end
        end
    end
    deactivate RegSvc
    deactivate View
```

---

### 3.2 Sequence Diagram 2: Online/Offline Spreadsheet Export (`UC-02`)

```mermaid
sequenceDiagram
    autonumber
    actor Lecturer as 💻 Lecturer Browser
    participant View as :ExportController
    participant ExpSvc as :SpreadsheetExportService
    participant DB as :PostgreSQL16DB

    Lecturer->>View: GET /api/v1/sessions/{code}/export/{format}/ (format = csv | xlsx)
    activate View
    View->>ExpSvc: export_session_csv(session) / export_session_xlsx(session)
    activate ExpSvc
    ExpSvc->>DB: SELECT * FROM classroom_attendancerecord<br/>WHERE session_id = $1 ORDER BY checked_in_at ASC
    activate DB
    DB-->>ExpSvc: List[AttendanceRecord]
    deactivate DB
    ExpSvc->>ExpSvc: Format rows in memory (UTF-8-BOM CSV or OpenPyXL Workbook)
    ExpSvc-->>View: file_bytes
    deactivate ExpSvc
    View-->>Lecturer: 200 OK (Content-Disposition: attachment; filename="attendance_{code}.csv|.xlsx")
    deactivate View
```

---

### 3.3 Sequence Diagram 3: Instant Classroom Poll Launch & Atomic Voting (`UC-04`)

```mermaid
sequenceDiagram
    autonumber
    actor Lecturer as 💻 Lecturer
    actor Student as 📱 Student
    participant API as :PollAPIController
    participant IntSvc as :ClassroomInteractionService
    participant DB as :PostgreSQL16DB

    Lecturer->>API: POST /api/v1/sessions/{code}/polls/<br/>{question, options: ["A", "B", "C"]}
    activate API
    API->>IntSvc: create_poll(session, question, options)
    IntSvc->>DB: UPDATE Poll SET is_active=False WHERE session_id=$1;<br/>INSERT Poll & PollOptions
    DB-->>IntSvc: poll
    IntSvc-->>API: poll
    API-->>Lecturer: 201 Created (Poll Active)
    deactivate API

    Student->>API: POST /api/v1/polls/{poll_id}/vote/<br/>{student_id, option_id}
    activate API
    API->>IntSvc: cast_vote(poll, option_id, student_id)
    activate IntSvc
    IntSvc->>DB: BEGIN ATOMIC TRANSACTION<br/>1. INSERT PollVote (Unique: poll_id, student_id)<br/>2. UPDATE PollOption SET vote_count = vote_count + 1
    alt Student already voted in this poll
        DB-->>IntSvc: IntegrityError
        IntSvc-->>API: Raise DuplicateVoteError
        API-->>Student: 409 Conflict (RFC 9457: Already Voted)
    else Vote recorded
        DB-->>IntSvc: COMMIT
        IntSvc-->>API: vote_result + updated tallies
        API-->>Student: 201 Created (Updated Poll Percentages)
    end
    deactivate IntSvc
    deactivate API
```

---

### 3.4 Sequence Diagram 4: ML Video Summary & Deep LLM Homework Comparison (`UC-05` & `UC-06`)

```mermaid
sequenceDiagram
    autonumber
    actor User as 💻 Lecturer / 📱 Student
    participant API as :AIController
    participant AISvc as :AIService
    participant Gemini as 🤖 Google Gemini API
    participant DB as :PostgreSQL16DB

    User->>API: POST /api/v1/homework/{assignment_id}/analyze/
    activate API
    API->>AISvc: review_and_compare_homework(assignment)
    activate AISvc
    AISvc->>DB: SELECT all HomeworkSubmissions for assignment_id
    DB-->>AISvc: submissions[]
    AISvc->>Gemini: POST generateContent (timeout=8.0s)<br/>Prompt: Evaluate each submission & compare across cohort
    alt Gemini API responds within 8.0s
        Gemini-->>AISvc: Structured JSON (individual reviews + cohort matrix)
    else Network Timeout / No API Key (Graceful Degradation)
        AISvc->>AISvc: Run deterministic local comparative analyzer
    end
    AISvc->>DB: UPDATE HomeworkSubmissions & HomeworkAssignment
    DB-->>AISvc: Updated entities
    AISvc-->>API: Comparative review report JSON
    deactivate AISvc
    API-->>User: 200 OK (Individual Reviews + Cohort Matrix)
    deactivate API
```

---

## 4. UML State Machine Diagram: Lecture Session & 15s Token Lifecycle (Lecture 02a Slide 16)

```mermaid
stateDiagram-v2
    [*] --> ActiveSession : Lecturer creates session
    
    state ActiveSession {
        [*] --> Bucket_T : Every 15s (bucket = floor(t/15))
        Bucket_T --> GraceWindow_T_Minus_1 : 15s elapsed (New QR projected)
        GraceWindow_T_Minus_1 --> ExpiredToken : Next 15s elapsed (>30s total)
        note right of Bucket_T : QR Token & 4-Digit PIN<br/>accepted (201 Created)
        note right of GraceWindow_T_Minus_1 : Still accepted to prevent<br/>boundary scan failures
        note right of ExpiredToken : Rejected with 403 Forbidden
    }

    ActiveSession --> ClosedSession : Lecturer clicks "Close Session"<br/>[Comments switch from LIVE to OFFLINE]
    ClosedSession --> ActiveSession : Lecturer clicks "Reopen Session"
    ClosedSession --> SummarizedSession : Lecturer runs ML Video Summary
    SummarizedSession --> [*]
```

---

## 5. Production REST API Contract (Lecture 02a Slide 17 & Lecture 04a Slide 15)

| Method & Path | Purpose | Request Body / Params | Success Response | Error Responses (RFC 9457 `application/problem+json`) |
| :--- | :--- | :--- | :--- | :--- |
| `GET /api/v1/sessions/<code>/live-state/` | Fetch live QR SVG, corner PIN, countdown, attendance roster, active poll, and Q&A feed. | Query: `?student_id=<opt>` | `200 OK` JSON | `404 Not Found` |
| `POST /api/v1/sessions/<code>/checkin/` | Register student attendance via QR token or 4-digit PIN. | `{"student_id": "318920100", "student_name": "Dana Levi", "token": "1a4b8f3791a7"}` | `201 Created` | `403 Forbidden` (Expired token / Device lock), `409 Conflict` (Already checked in / Session closed), `422 Unprocessable` |
| `GET /api/v1/sessions/<code>/export/csv/` | Download offline UTF-8-BOM CSV spreadsheet. | None | `200 OK` (`text/csv`) | `404 Not Found` |
| `GET /api/v1/sessions/<code>/export/xlsx/` | Download offline formatted Excel `.xlsx` spreadsheet. | None | `200 OK` (`application/vnd.openxmlformats...`) | `404 Not Found` |
| `POST /api/v1/sessions/<code>/comments/` | Submit a live or offline student comment/suggestion. | `{"student_id": "...", "student_name": "...", "content": "..."}` | `201 Created` | `422 Unprocessable Entity` |
| `POST /api/v1/comments/<id>/upvote/` | Atomically upvote a student comment. | None | `200 OK` (`{"upvotes": 5}`) | `404 Not Found` |
| `POST /api/v1/sessions/<code>/polls/` | Launch an on-the-spot KISS poll. | `{"question": "...", "options": ["A", "B"]}` | `201 Created` | `422 Unprocessable Entity` |
| `POST /api/v1/polls/<id>/vote/` | Cast a single student vote on an active poll. | `{"student_id": "...", "option_id": 12}` | `201 Created` | `409 Conflict` (Already voted / Poll closed) |
| `POST /api/v1/sessions/<code>/video-summary/` | Generate ML summary for class recording/transcript. | `{"transcript": "..."}` | `200 OK` (`{"video_summary": {...}}`) | `422 Unprocessable Entity` |
| `POST /api/v1/homework/<id>/submit/` | Submit student homework & trigger comparative LLM review. | `{"student_id": "...", "student_name": "...", "content": "..."}` | `201 Created` | `422 Unprocessable Entity` |
| `POST /api/v1/homework/<id>/analyze/` | Run cohort-wide comparative LLM homework evaluation. | None | `200 OK` (`{"cohort_summary": {...}}`) | `404 Not Found` |
