# Smart Class — Software Requirements Specification (SRS)

**Project:** Smart Class — Web-Based Classroom Engagement & AI Assessment Tool
**Course:** Introduction to Software Engineering (OOP/OOD), Ariel University
**Standard Alignment:** IEEE 830 / Lecture 02a (Integrated Use Cases inside SRS)
**Document Role:** Assignment Ex2 To-Do #5 & #6

---

## 1. System Overview & Actors

| Actor | Auth Mechanism | Responsibilities & Access Boundaries |
| :--- | :--- | :--- |
| **Lecturer** *(Authenticated Teacher)* | Django Auth (`username` + `password` via `/accounts/login/`; accounts are provisioned by an administrator via `/management-dashboard/` — public self-registration returns `403`) | Creates courses; uploads `.csv`/`.xlsx` student rosters; opens/closes lecture sessions; sets late cutoffs; displays projector QR/PIN; uploads classroom photo for CV headcount; approves/rejects `Not on Roster` students; toggles manual attendance; exports sheets; moderates/replies/resolves Q&A; launches preset/custom polls; generates, edits, and publishes AI student summaries while reviewing private AI teaching-quality feedback; creates homework assignments and triggers batch `0–100` peer-comparative reviews; adds and removes lesson files for the AI tutor and reads the anonymous summary of what confused students. |
| **Student** *(Zero-Password Participant)* | Enters **`Student ID`** + **`Full Name`**; the server then identifies the student only by a signed HTTP-only cookie (browser `localStorage` only pre-fills the forms; there is no password) | Scans QR or enters 4-digit PIN to check in; submits `Question` / `Suggestion` items (optionally anonymous to peers), replies 1-level, and upvotes; votes once in active survey polls (results shown post-vote); reads published lecture summaries; submits homework via GitHub URL or file/code upload and views own `0–100` score, feedback, and anonymized class standing; downloads lesson files and, while the lesson is open, asks the AI tutor and may send an approved question to Q&A. |
| **Google Gemini API** *(External AI Actor)* | HTTPS (`google-genai`, default `gemini-3.5-flash-lite` with fallback `gemini-3.5-flash` → `gemini-3.1-flash-lite`) | Processes lecture media/transcripts into 4-section student draft summaries plus a private lecturer teaching-quality review (Part 5), and performs cohort batch homework evaluation returning `0–100` scores and qualitative peer insights (Part 6); answers tutor questions from the lesson files, drafts questions for the lecturer and summarizes what confused students (Part 7). |
| **GitHub API / Public Git** *(External Repo Actor)* | HTTPS read-only fetch | Supplies source trees from student-submitted public GitHub URLs for batch homework analysis. |

---

## 2. Integrated Use Case Model (UML)

```mermaid
flowchart LR
    Lecturer(["Lecturer (Authenticated)"])
    Student(["Student (ID + Full Name)"])
    Gemini(["Google Gemini API"])
    GitHub(["GitHub Public Repo"])

    subgraph SmartClass ["Smart Class Web System"]
        UC1["UC-01: Manage Course Roster & Sessions"]
        UC2["UC-02: QR/PIN Check-In & Pending Approval"]
        UC2P["UC-02b: Photo Headcount Audit (OpenCV+YOLO)"]
        UC3["UC-03: Online Attendance & CSV/XLSX Export"]
        UC4["UC-04: Live/Offline Tagged Q&A & Replies"]
        UC5["UC-05: On-the-Spot Sequential Polls"]
        UC6["UC-06: Lecture Summary & Teaching Review"]
        UC7["UC-07: Batch Homework Review (0-100) & Peer Comparison"]
        UC8["UC-08: AI Tutor for an Open Lesson"]
    end

    Lecturer --> UC1
    Lecturer --> UC2
    Lecturer --> UC2P
    Lecturer --> UC3
    Lecturer --> UC4
    Lecturer --> UC5
    Lecturer --> UC6
    Lecturer --> UC7
    Lecturer --> UC8

    Student --> UC2
    Student --> UC4
    Student --> UC5
    Student --> UC6
    Student --> UC7
    Student --> UC8

    UC6 --> Gemini
    UC7 --> Gemini
    UC7 --> GitHub
    UC8 --> Gemini
```

---

## 3. Formal Use Case Specifications (6-Part Format)

### UC-01: Course Creation, Roster Upload & Lecture Session Launch
- **Actors:** Lecturer.
- **Preconditions:** Lecturer is authenticated via Django Auth (`User`).
- **Main Flow:**
  1. Lecturer creates a `Course` (`code`, `title`, `semester`).
  2. Lecturer uploads a `.csv` or `.xlsx` roster containing at least `Student ID` and `Full Name`.
  3. `RosterService` validates headers, strips BOM/whitespace, normalizes IDs, and upserts `CourseRosterEntry` rows.
  4. Before class, Lecturer opens a `LectureSession` (with `title`, `late_cutoff_minutes`, auto-generated short `session_code`, and `hmac_secret`).
- **Postconditions:** Course roster is active; session transitions to `ACTIVE` and opens projector + student endpoints.
- **Exceptions:** Malformed file or missing required `Student ID` / `Full Name` columns returns RFC 9457 `400 Bad Request` listing invalid row numbers.

### UC-02: Fraud-Resistant QR/PIN Check-In, Pending Approval & Photo Headcount
- **Actors:** Student, Lecturer.
- **Preconditions:** `LectureSession.status == ACTIVE`.
- **Main Flow:**
  1. Projector renders inline SVG QR (`/attend/<code>/?t=<token>`) and a corner 4-digit PIN rotating every `15s`.
  2. Student scans QR (or visits `/s/<code>/` and enters the 4-digit PIN), enters `Student ID` and `Full Name` (auto-filled from `localStorage` on repeat visits), and submits.
  3. `AttendanceTokenService` verifies the HMAC token/PIN within the current bucket or `-1` bucket (`30s` total grace window). **If the student has no saved `Student ID` + `Full Name` (no identity cookie/`localStorage`) and arrived via QR, one extra bucket (`-2`) is accepted for the QR token only (`45s` total)** so entering the identity and clicking *Save ID* does not expire the scan; the 4-digit PIN always keeps the `30s` window.
  4. `AttendanceRegistrationService` verifies the browser's signed `device_lock` cookie has not already checked in another `Student ID` for this session.
  5. System checks `CourseRosterEntry` by **`Student ID`**:
     - Found -> creates `AttendanceRecord` with `approval_status = APPROVED`.
     - Not found -> accepts submission anyway with `approval_status = PENDING` and flag `not_on_roster = True`.
  6. Time elapsed vs. `late_cutoff_minutes` assigns `status = PRESENT` or `LATE`. The student sees *"Checked in successfully!"* for 10s, after which polling shows *"You are already checked in for this lesson…"*.
  7. Mid-lecture, Lecturer uploads a single classroom photo; `PhotoHeadcountService` runs local CPU **OpenCV + `YOLOv8n`/`YOLO11n` ONNX Runtime**, stores integer `photo_headcount`, shows Lecturer the QR vs. Photo gap (with optional manual adjustment field), and **discards raw photo bytes immediately**.
- **Postconditions:** Student attendance is atomically committed (`UniqueConstraint(session, student_id)`); device cookie is set; raw image is gone.
- **Exceptions:** Expired token/PIN -> `401 Unauthorized`; second `Student ID` from same device -> `409 Conflict` (`DEVICE_LOCKED`); duplicate check-in by same `Student ID` -> `409 Conflict` (`ALREADY_CHECKED_IN`); unreadable photo -> `422 Unprocessable Entity`.

### UC-03: Online Attendance Moderation & Dual-Scope Spreadsheet Export
- **Actors:** Lecturer.
- **Preconditions:** Lecturer owns the `Course` / `LectureSession`.
- **Main Flow:**
  1. Lecturer opens the Online Attendance Table, searches by ID/Name, and filters by `All`, `Present`, `Late`, `Absent`, or `Not on Roster`.
  2. For `Pending (Not on Roster)` rows, Lecturer clicks **Approve** (optionally enrolling into `CourseRosterEntry`) or **Reject** (`approval_status = REJECTED`).
  3. Lecturer may click **Present / Late / Absent** toggles for any student who had phone issues or arrived late.
  4. Lecturer chooses **Export Format (`CSV UTF-8-BOM` or `.xlsx`)** and **Scope (`Current Lecture Sheet` or `Full-Course Matrix`)**.
  5. `SpreadsheetExportService` generates the file excluding `Rejected` rows, marking `Pending (Not on Roster)` rows visibly, computing enrolled percentages (Course Matrix), and appending the **Session Summary** block (Date, Title, Total Enrolled, Present/Late/Absent, Photo Headcount, QR vs. Photo Gap).
- **Postconditions:** Downloaded spreadsheet renders Hebrew and English text cleanly in Excel/Sheets with zero encoding corruption.
- **Exceptions:** Unauthorized lecturer attempting export receives `403 Forbidden`.

### UC-04: Live & Offline Tagged Q&A Feed with Anonymity and Replies
- **Actors:** Student, Lecturer.
- **Preconditions:** `LectureSession` exists (`ACTIVE` -> `LIVE` badge, or `CLOSED` -> `OFFLINE` badge).
- **Main Flow:**
  1. Student enters message body, selects category **`Question`** or **`Suggestion`**, optionally checks **"Post Anonymously to Peers"**, and submits (the server takes the `Student ID` from the signed cookie and ignores any ID in the request; `Full Name` comes with the submission).
  2. Classmates view peer items (showing author name or `"Anonymous Peer"` if masked) while the Lecturer dashboard always displays real `Student ID` and `Full Name`.
  3. Classmates or Lecturer post **1-level replies** (`CommentReply`); students click **Upvote** (`F('upvotes') + 1`).
  4. Lecturer clicks **"Mark as Answer / Resolved"**, pins high-value questions to the top, or hides off-topic comments.
  5. After the lecture closes, Q&A stays writable (`OFFLINE` badge) for async homework and exam clarifications.
  6. The projector view lists top pinned/upvoted questions with the author's name (or `"Anonymous Peer"` when masked) and all replies.
- **Postconditions:** Thread state updates every `2s` during live class and persists permanently for post-class review.
- **Exceptions:** Empty body or non-session moderation attempt by a student returns `400` / `403`.

### UC-05: On-the-Spot Sequential Survey Polls
- **Actors:** Lecturer, Student.
- **Preconditions:** `LectureSession.status == ACTIVE`.
- **Main Flow:**
  1. Lecturer clicks either a **Preset Template** (`Understanding Check`, `Pace Check`, `A/B/C/D`, `Yes/No`) OR enters a custom prompt with `2–5` options (survey-only; no correct-answer flag).
  2. Any previously `ACTIVE` poll in the session is automatically closed and moved to **Session Poll History**.
  3. Student screens poll and display the new active prompt + choices (**percentage bars hidden prior to voting**).
  4. Student casts one vote; `UniqueConstraint(poll, student_id)` ensures exactly one vote while `F('vote_count') + 1` increments the chosen option safely under high concurrency.
  5. Immediately after voting (or once Lecturer closes the poll), student sees live percentages.
- **Postconditions:** Sequential poll archive preserved under Session Poll History.
- **Exceptions:** Second vote by same `Student ID` on the same poll -> `409 Conflict`.

### UC-06: Gemini Lecture Summary & Private Teaching-Quality Review (Multi-Format Draft & Publish)
- **Actors:** Lecturer, Google Gemini API, Student.
- **Preconditions:** `GEMINI_API_KEY` configured; lecturer owns the `LectureSession`.
- **Main Flow:**
  1. Lecturer uploads a transcript (`.vtt`, `.srt`, `.txt`), pastes raw lecture notes, OR uploads audio/video (`.mp4`, `.m4a`, `.mp3`).
  2. `GeminiAIService` sends the text or uploaded media file exclusively to **Google Gemini (default `gemini-3.5-flash-lite`; on 503/429/404 it retries once and falls back to `gemini-3.5-flash`, then `gemini-3.1-flash-lite`)** requesting:
     - **Student Material Summary (4 structured blocks):** *(1) Executive Summary, (2) Key Technical Concepts & Definitions, (3) Topic Timeline / Segments, (4) Next-Class Action Items*.
     - **Private Lecturer Teaching-Quality Review (`teaching_review`):** *(1) Overall Teaching Assessment (`overall_assessment`), (2) What Went Well (`what_went_well`), (3) Areas for Improvement (`areas_for_improvement`), (4) Actionable Recommendations (`actionable_recommendations`)*.
  3. Any temporary audio/video upload is purged once Gemini completes extraction.
  4. The 4-part material summary is saved in `video_summary_draft` (`summary_status = DRAFT`) for inline editing, and the private critique is saved separately in `LectureSession.teaching_review` (visible only to the Lecturer).
  5. Lecturer reviews the private Teaching-Quality Review, optionally edits the 4-part student draft, and clicks **"Publish to Students"**, setting `summary_status = PUBLISHED` and copying *only* the 4 student-facing blocks into `video_summary_published`.
- **Postconditions:** Published 4-part material summary renders on the student course/session view; `teaching_review` remains strictly private to the Lecturer dashboard and never leaks to students.
- **Exceptions:** Gemini API error/timeout/quota returns RFC 9457 `503 Service Unavailable` with retry guidance (never generates synthetic fallback text).

### UC-07: Batch Homework Review (GitHub / Upload, `0–100` Score & Anonymized Peer Insights)
- **Actors:** Lecturer, Student, GitHub API, Google Gemini API.
- **Preconditions:** Lecturer has created a `HomeworkAssignment` for the course; students have submitted work.
- **Main Flow:**
  1. Lecturer creates a `HomeworkAssignment` (title, prompt and/or PDF/PPTX attachment, optional **future-only** due date + time); students submit while it is not past due (`is_past_due` blocks later submissions). Lecturers can edit/delete assignments; students can delete and resubmit their own submission.
  2. Student submits either a **public GitHub repository URL** OR code/text/file upload (`Student ID` from the signed cookie, `Full Name` from the form).
  3. After the deadline/collection, Lecturer clicks **"Run Batch Peer Review"**.
  4. For GitHub submissions, `GitHubRepoService` fetches allowed source files (ignoring binaries/vendor folders and respecting byte caps).
  5. `GeminiAIService` evaluates the entire batch comparatively across all submissions, which are sent under neutral labels (`S1`, `S2`, ...) with recorded names and IDs removed. If the assignment has no explicit rubric, it first derives a structured 100-point rubric from the assignment document and applies the same rubric to every student. It assigns each student:
      - `score` (**`0–100` integer**),
      - focused qualitative feedback paragraph (per-question strengths, gaps, specific improvements; mistakes made by 2+ submissions are labelled as shared, e.g. *"Most students in the class made the same mistake on Question 2"*),
      - `anonymized_peer_insight` (e.g., *"Your architecture separated UI and services cleanly (top quartile); ~30% of the class skipped error handling."*).
  6. Lecturer views the **unmasked Cohort Matrix** (all Student IDs, Names, Repo/Upload links, `0–100` scores, and comparative summary) and publishes results.
  7. Each Student views *only* their own `0–100` score, qualitative feedback, and anonymized peer insight.
- **Postconditions:** `HomeworkAssignment.cohort_summary` and `HomeworkSubmission` grades persisted; zero cross-student code/identity leakage.
- **Exceptions:** Unreachable/private GitHub URL records a per-submission fetch warning without crashing remaining cohort evaluations; Gemini outage returns `503` without partial fabricated scores.

### UC-08: AI Tutor for an Open Lesson (Lesson Files, Questions, Ask the Lecturer, Closing Summary)
- **Actors:** Lecturer, Student, Google Gemini API.
- **Preconditions:** Lecturer owns the `LectureSession`; the student has access to the lesson (course roster or approved attendance) and a signed identity cookie; `GEMINI_API_KEY` is configured.
- **Main Flow:**
  1. Lecturer adds PDF or `.pptx` files to the lesson. A warning next to the upload says that students can download each file exactly as uploaded, including speaker notes. `LessonMaterialService` checks type, size (20 MB), readable text and the lesson limits (5 files, 120,000 characters in total) and stores the file and the text of each page or slide.
  2. Lecturer opens the lesson. The student opens the **AI Tutor** tab, which states that answers are AI-generated and may be wrong, that the chat is deleted when the lesson closes and that the lecturer gets an anonymous summary. It shows how many messages remain today.
  3. Student types a free question. `TutorService` checks that the lesson is open and has files, reserves one of the student's 30 daily messages, and sends Gemini the tutor rules, the text of all current lesson files, up to 10 earlier messages and the question.
  4. The answer is shown in the language of the question (Hebrew or English) with the file and slide/page it used. References that do not exist are removed before the student sees them. The student may ask follow-up questions.
  5. If still confused, the student chooses **"Ask the lecturer"**. The tutor drafts a question from the chat; this counts as one message.
  6. Student edits the draft, optionally chooses to be anonymous to classmates (the lecturer still sees who asked), and posts it. The approved text is added once to the lesson's Q&A as a `Question`.
  7. Lecturer closes the lesson. In the same transaction all chats and drafts of the lesson are deleted, and a background job creates the anonymous summary from a temporary in-memory copy of the student messages.
  8. Lecturer reads **"What confused students"**: topics raised by at least 3 different students, the number of students for each and the related slides or pages.
- **Alternative Flows:**
  - *3a. Question not covered by the files:* the tutor says so, shows no reference and offers to send it to the lecturer.
  - *3b. Greeting or thanks:* a normal reply without references or offers.
  - *3c. Lesson without files:* the tutor says it is not available yet; Q&A stays available.
  - *5a. Cancel:* the student cancels the draft and nothing is posted.
  - *7a. Fewer than 3 students sent messages, or no topic reaches 3 students:* the summary says there was not enough activity.
  - *7b. Lesson reopened:* every student starts an empty chat; earlier summaries are kept and the next closing adds a new one.
  - *Any time while the lesson is open:* the student may delete the chat. Deleted messages are not used in the summary and the daily limit is not reset.
- **Postconditions:** No chat of a closed lesson remains; posted questions stay in Q&A; lesson files stay downloadable; the summary holds no names, IDs or quoted messages.
- **Exceptions:** No access or no identity cookie -> `403 Forbidden`; lesson not open -> `409` (`TUTOR_LESSON_CLOSED`), including a lesson that closes while an answer is being prepared; empty or over 2,000-character message -> `422`; daily limit -> `429` (`TUTOR_DAILY_LIMIT`); previous message still being answered -> `409` (`TUTOR_ANSWER_IN_PROGRESS`); too many answers at once -> `503` (`TUTOR_BUSY`); AI failure, timeout or unusable reply -> `503` (`GEMINI_UNAVAILABLE`), the typed text stays and the message is not counted; rejected upload -> `422` with the reason. If the summary fails after one retry, the lesson is still closed and the lecturer is told that no summary could be created.

---

## 4. Check-In & Photo Headcount Activity Diagram

```mermaid
flowchart TD
    A["Student scans 15s QR or enters 4-digit PIN"] --> B{"Valid token within 30s grace window?<br/>(QR without saved identity: 45s)"}
    B -- No --> B1["401 Expired/Invalid Token -> Re-scan Projector"]
    B -- Yes --> C["Enter Student ID + Full Name (auto-filled if returning)"]
    C --> D{"Device lock cookie already bound to another ID?"}
    D -- Yes --> D1["409 Device Locked (Anti-Proxy)"]
    D -- No --> E{"Student ID exists in CourseRosterEntry?"}
    E -- Yes --> F["approval_status = APPROVED"]
    E -- No --> G["approval_status = PENDING (Flag: Not on Roster)"]
    F --> H{"Submitted after late_cutoff?"}
    G --> H
    H -- No --> I["status = PRESENT"]
    H -- Yes --> J["status = LATE"]
    I --> K["PostgreSQL UNIQUE(session, student_id) Commit + Set Cookie"]
    J --> K

    L["Lecturer uploads 1 Classroom Photo"] --> M["PhotoHeadcountService (OpenCV + YOLO ONNX CPU)"]
    M --> N["Store integer photo_headcount & Discard Photo Bytes Immediately"]
    N --> O["Display QR/Roster Count vs. Photo Headcount Gap"]
```

---

## 5. Complete Functional Requirements Catalog (`REQ-*`)

### 5.1 Foundation & Course Rosters (`REQ-CORE`)
- **`REQ-CORE-01` (Multi-Teacher Auth):** Lecturers sign in via Django Auth (`django.contrib.auth`); accounts are provisioned by an administrator (Django admin at `/management-dashboard/`) and public self-registration is disabled. Courses, rosters, sessions, polls, summaries, and homework assignments enforce ownership checks (`course.lecturer == request.user`).
- **`REQ-CORE-02` (Course Roster Ingestion):** Teachers must be able to upload `.csv` or `.xlsx` rosters containing at least `Student ID` and `Full Name` (case-insensitive header mapping, UTF-8-BOM safe) and manually add/edit/delete individual `CourseRosterEntry` rows or clear the roster; editing or deleting a roster Student ID cascades to that student's attendance, homework submissions, comments, replies, upvotes, and poll votes.
- **`REQ-CORE-03` (Zero-Password Student Identity):** Students never create accounts or passwords. A student enters `Student ID` (validated Israeli ID) and `Full Name` at identification or check-in, and the server stores them in signed HTTP-only cookies. All other student endpoints identify the student only by the signed cookie and ignore a `student_id` or `author_id` sent in the request; `localStorage` only pre-fills forms. The ID is not proven to belong to the person who types it.

### 5.2 Part 1 — Attendance & Photo Headcount (`REQ-ATT`)
- **`REQ-ATT-01` (Rolling 15s QR & Corner PIN):** Active sessions render an inline `<svg>` QR encoding `/attend/<code>/?t=<token>` plus a corner 4-digit PIN rotating every `15s` with a `1`-bucket (`30s` total) grace window. A QR scan by a student without a saved `Student ID` + `Full Name` additionally accepts the previous-previous bucket for the QR token (`45s` total); PIN stays at `30s`. After check-in the portal shows a *"Checked in successfully!"* confirmation for 10s before the *"already checked in"* state.
- **`REQ-ATT-02` (ID-Based Roster Matching & Pending Queue):** Check-ins match `CourseRosterEntry` strictly by `Student ID`. Unmatched IDs are saved with `approval_status = PENDING` (`not_on_roster = True`) until approved or rejected by the lecturer.
- **`REQ-ATT-03` (Device-Lock Anti-Cheat):** Each device/browser session binds to at most one `Student ID` per lecture via an HTTP-only signed cookie (`409 Conflict` if used for a second ID).
- **`REQ-ATT-04` (Late Cutoff & Manual Toggles):** Late arrivals after `late_cutoff_minutes` are tagged `LATE`; check-in stays open until session close; lecturers can manually mark/toggle any roster or pending student as `PRESENT`, `LATE`, or `ABSENT`.
- **`REQ-ATT-05` (Local Photo Headcount & Privacy Purge):** Uploading one classroom photo invokes local CPU **OpenCV + `YOLOv8n`/`YOLO11n` ONNX Runtime**, stores only the integer headcount (plus optional manual adjustment), and deletes image bytes immediately after counting.

### 5.3 Part 2 — Attendance Spreadsheets (`REQ-XLS`)
- **`REQ-XLS-01` (Interactive Online Moderation Table):** Live table displays `Pending`, `Approved`, and `Rejected` records with text search, status filtering (`All`, `Present`, `Late`, `Absent`, `Not on Roster`), and inline 1-click Approve/Reject and status toggles.
- **`REQ-XLS-02` (Dual-Scope Exports):** Both `CSV (UTF-8-BOM)` and `.xlsx (openpyxl)` exports support:
  1. **Per-Lecture Sheet** (single session details), and
  2. **Full-Course Attendance Matrix** (all course sessions as columns + overall `%` attended per enrolled student).
- **`REQ-XLS-03` (Summary Block & Exclusion Rules):** Exports include `Approved` and clearly marked `Pending (Not on Roster)` rows, omit `Rejected` rows, and append a Summary Block listing Date, Session Title, Total Enrolled, Present/Late/Absent totals, Photo Headcount, and **QR vs. Photo Match Gap**.

### 5.4 Part 3 — Real-Time & Offline Q&A (`REQ-QA`)
- **`REQ-QA-01` (Tagged Comments & Peer Anonymity):** Students submit items tagged `Question` or `Suggestion` with an optional *"Post Anonymously to Peers"* toggle (classmates see `"Anonymous Peer"` while the lecturer always sees `Student ID` and `Full Name`).
- **`REQ-QA-02` (1-Level Replies, Resolution & Upvotes):** Both peers and the lecturer can add 1-level `CommentReply` responses; lecturer can click *"Mark as Answer / Resolved"*, Pin, or Hide items; upvotes execute atomically (`F('upvotes') + 1`).
- **`REQ-QA-03` (Live -> Offline Continuity):** Active sessions display a `LIVE` badge with 2-second polling; closed sessions switch to `OFFLINE` and remain writable for post-class questions.
- **`REQ-QA-04` (Projector Q&A Visibility):** The projector view shows pinned/upvoted items with the public author name (`"Anonymous Peer"` when masked) and every reply (with public author names), not only the lecturer dashboard.

### 5.5 Part 4 — On-the-Spot Polls (`REQ-POLL`)
- **`REQ-POLL-01` (Preset & Custom Survey Polls):** Lecturer creates 1-click preset polls (`Understanding Check`, `Pace Check`, `A/B/C/D`, `Yes/No`) or custom `2–5` option prompts in **survey-only mode** (no correct answers/scores).
- **`REQ-POLL-02` (Sequential Active Poll + History):** Maximum one `ACTIVE` poll at a time per session; launching a new poll closes the previous one and archives it in the `Session Poll History` tab.
- **`REQ-POLL-03` (Blind Voting & Uniqueness):** Students cannot see option counts/percentages until they submit a vote or the poll closes; enforced by PostgreSQL `UniqueConstraint(poll, student_id)`.

### 5.6 Part 5 — Gemini Video & Transcript Summary + Lecturer Teaching Review (`REQ-AI-SUM`)
- **`REQ-AI-SUM-01` (Multi-Format Inputs):** Accepts `.vtt`, `.srt`, `.txt` files, pasted text, or `.mp4`, `.m4a`, `.mp3` audio/video uploads.
- **`REQ-AI-SUM-02` (Gemini-Only 4-Section Extraction):** Uses Google Gemini API (default `gemini-3.5-flash-lite`, configurable via `GEMINI_MODEL`, with automatic fallback to `gemini-3.5-flash` then `gemini-3.1-flash-lite` on busy/missing-model errors) exclusively (zero offline mock fallback) to produce *(1) Executive Summary, (2) Key Technical Concepts & Definitions, (3) Topic Timeline / Segments, (4) Next-Class Action Items*.
- **`REQ-AI-SUM-03` (Draft & Publish Workflow):** Saved in `DRAFT` status for lecturer review/editing; becomes student-visible only upon explicit publish action.
- **`REQ-AI-SUM-04` (Private Lecturer Teaching-Quality Review):** Alongside the 4-part student material summary, Gemini generates a structured private teaching-quality review (`overall_assessment`, `what_went_well`, `areas_for_improvement`, `actionable_recommendations`) grounded in the lecture's delivery, clarity, pacing, explanations, and Q&A handling. It is persisted separately in `LectureSession.teaching_review`, displayed exclusively in the Lecturer Control Center (persisting across draft edits and publish, and cleared only when the summary is deleted or regenerated), and **strictly omitted** from `video_summary_published` and all student-facing views/endpoints.

### 5.7 Part 6 — Batch Homework Review (`REQ-AI-HW`)
- **`REQ-AI-HW-01` (Dual Submission):** Students submit either a public GitHub repository URL (`https://github.com/<owner>/<repo>`) or direct text/file upload with `Full Name`; the `Student ID` comes from the signed cookie.
- **`REQ-AI-HW-02` (Batch Cohort `0–100` Evaluation):** Lecturer triggers comparative cohort batch analysis via Gemini (same model chain as `REQ-AI-SUM-02`) + GitHub source fetcher; produces a **`0–100` integer score**, focused qualitative feedback paragraph, and anonymized comparative notes per student.
- **`REQ-AI-HW-03` (Cohort Privacy Isolation):** Students view only their own `0–100` score, feedback paragraph, and anonymized peer percentages; lecturer views the full unmasked cohort matrix.
- **`REQ-AI-HW-04` (Deadlines & Assignment Management):** Assignments may carry an optional future-only due date + time (`is_past_due` rejects later submissions and edits to submissions); lecturers can edit/delete assignments and replace the PDF/PPTX attachment; students can delete and resubmit their own submission.
- **`REQ-AI-HW-05` (Rubric-Derived Grading & Class-Level Feedback):** When the assignment lacks an explicit rubric, Gemini derives a 100-point rubric from the assignment document and applies it uniformly; feedback states that "more/most students in the class" made a mistake only when 2+ submissions in the batch actually made it, and `cohort_summary` lists common shared mistakes per part.

### 5.8 Student Hub (`REQ-HUB`)
- **`REQ-HUB-01` (Two-Level Student Navigation):** `/student/` lets a student identify once (Student ID) and lists the courses they belong to (roster or approved attendance) plus a join-by-session-code box; `/student/courses/<id>/` lists that course's lessons (live/past, published summaries) and homework. Access is gated by roster/approved attendance and never exposes other courses or classmates.

### 5.9 Part 7 — AI Tutor (`REQ-TUT`)
The `FR-*` numbers refer to the feature specification (`specs/001-ai-tutor/spec.md`).

- **`REQ-TUT-01` (Lesson Files) [FR-001, FR-002, FR-003]:** The course's lecturer can add, list and remove PDF or `.pptx` files of a lesson, also while it is closed. An upload is refused with an explanation if the type is not supported, the file is empty, damaged, larger than 20 MB or has no readable text, or if the lesson would exceed 5 files or 120,000 characters of text. No file is used only in part.
- **`REQ-TUT-02` (Download & Warning) [FR-004, FR-005]:** A warning next to the upload always states that students can download the file exactly as uploaded, including speaker notes. Students with access to the lesson can download the original file, during the lesson and after it.
- **`REQ-TUT-03` (Free Questions While Open) [FR-006, FR-010, FR-011]:** While the lesson is open, a student with access can ask free questions and follow-ups (up to 10 earlier messages are sent as context) without uploading anything. Messages (1 to 2,000 characters) and draft requests are refused with a reason when the lesson is not open.
- **`REQ-TUT-04` (Grounded Answers) [FR-007, FR-008, FR-009]:** Answers are based only on all current files of the lesson. An answer that explains lesson content shows at least one existing file and slide/page reference (at most 5). A reply without a valid reference is requested once more and then reported as an error. A question the files do not cover is answered by saying so and offering to ask the lecturer.
- **`REQ-TUT-05` (Language & AI Labelling) [FR-012, FR-013]:** Answers are in the language of the student's message, Hebrew or English, with the correct text direction, and tutor messages are labelled as AI-generated and possibly wrong.
- **`REQ-TUT-06` (Daily Limit & Failures) [FR-014, FR-015]:** Each student has 30 messages a day across all courses (reset at midnight Israel time) and sees how many remain. A failed answer is not counted, deleting a chat does not reset the count, a resent finished request returns the saved answer without counting again, and a failure shows a clear error, keeps the typed text and never shows an invented answer.
- **`REQ-TUT-07` (Ask the Lecturer) [FR-016, FR-017, FR-018]:** On request the tutor drafts a question (up to 1,000 characters) from the chat. Nothing is posted before the student approves it; the student can edit or cancel it. The approved text is posted once to the lesson's Q&A, with the existing anonymous-to-classmates option.
- **`REQ-TUT-08` (Chat Privacy) [FR-022, FR-023, FR-024]:** A chat opens only in the browser where it started and for the same student identity; a Student ID alone does not open it. Lecturers cannot read chats in the app. Students are told before their first message that the chat is deleted at closing and summarized anonymously, and can delete it while the lesson is open.
- **`REQ-TUT-09` (Data Sent to the AI & Injection) [FR-021, FR-025]:** Names and IDs from the app's records are not sent to the AI service: tutor requests do not include them, the summary request removes them from files and messages, and homework grading sends submissions under neutral labels with them removed. Files and messages are marked as data; they cannot change the tutor's rules or post anything. Text that a student types into a tutor question is sent as typed.
- **`REQ-TUT-10` (Closing: Deletion & Summary) [FR-019, FR-020, FR-026, FR-027]:** Closing a lesson deletes its chats and drafts at once, so students lose access immediately. A summary of confusing topics (topic, number of different students, slides/pages) is then created in the background and shown only to the course's lecturer. It contains no names, IDs or quoted messages and hides topics raised by fewer than 3 students. Closing does not wait for or fail because of the summary; after one failed retry the lecturer is told that there is none.

---

## 6. Behavior-Driven Acceptance Scenarios (Gherkin)

```gherkin
Feature: Attendance Check-In, Pending Approval & Photo Headcount
  Scenario: Unrecognized student checks in within 30s grace window and is audited by photo
    Given course "CS101" has a roster with student "123456789"
    And lecture session "L01" is ACTIVE with a 15-minute late cutoff
    When student "999999999" ("Dana Cohen") scans the valid QR within 20 seconds (previous 15s bucket)
    Then the check-in succeeds with HTTP 201 and approval_status "PENDING"
    And a signed device-lock cookie is returned
    When a classmate tries to submit student "123456789" from the same browser cookie
    Then the server rejects the request with HTTP 409 Conflict ("DEVICE_LOCKED")
    When the lecturer uploads a lecture-hall photo showing 22 people
    Then PhotoHeadcountService stores integer 22, reports the QR vs Photo gap, and deletes the image

  Scenario: First-time student without saved identity gets an extra 15s QR grace window
    Given lecture session "L01" is ACTIVE
    And student "318920204" ("Noam Cohen") has no saved Student ID / Full Name cookie
    When the student scans the QR and opens /attend/<code>/?t=<token>
    And types the Student ID and Full Name and clicks "Save ID" 35 seconds after the token's bucket started
    Then the check-in succeeds with HTTP 201 and check_in_method "QR_SCAN" (45s total QR window)
    And the identity is saved so the next visit is auto-filled
    When the same QR token is submitted 50 seconds after its bucket started
    Then the server rejects it with HTTP 401 Unauthorized
    When a returning student who already has a saved identity submits the same QR token 35 seconds after its bucket started
    Then the standard 30s window applies and the check-in is rejected with HTTP 401 Unauthorized

Feature: Lecture Summary & Private Teaching-Quality Review
  Scenario: Lecturer generates summary with private teaching critique and publishes only material summary to students
    Given lecture session "L01" belongs to Lecturer A
    When Lecturer A uploads a lecture transcript or audio/video file to generate a draft summary
    Then GeminiAIService saves the 4-part student draft in video_summary_draft (status "DRAFT")
    And saves a private teaching_review (overall_assessment, what_went_well, areas_for_improvement, actionable_recommendations) visible on Lecturer A's dashboard
    When Lecturer A publishes the summary to students
    Then students see the 4-part published material summary
    And zero teaching_review fields appear in student live-state or HTML responses

Feature: Privacy-Preserving Batch Homework Evaluation (0-100)
  Scenario: Student submits GitHub URL and views own score without seeing classmates' code
    Given assignment "HW2" has 15 student submissions including public GitHub URLs
    When the lecturer runs "Batch Peer Review"
    Then GeminiAIService outputs a 0-100 score, qualitative paragraph, and anonymized peer note for each student
    When student "123456789" views their HW2 feedback page
    Then they see their score (e.g., 88/100) and anonymized cohort context
    And zero classmate names or repository URLs are present in the HTTP response

Feature: AI Tutor in an Open Lesson
  Scenario: Student gets an answer with a real slide reference
    Given lesson "L01" is ACTIVE and has the file "week1.pptx"
    And student "123456789" has access to the lesson and a signed identity cookie
    When the student asks "What does encapsulation do?"
    Then the tutor answers with HTTP 201 and a reference to an existing slide of "week1.pptx"
    And the student has 29 messages left today

  Scenario: A failed answer is not counted
    Given lesson "L01" is ACTIVE with files and the AI service is unavailable
    When the student sends a question
    Then the server returns HTTP 503 with code "GEMINI_UNAVAILABLE"
    And no message is saved and the number of remaining messages is unchanged

  Scenario: Nothing is posted to Q&A before approval
    Given a student has a chat with the tutor in lesson "L01"
    When the student chooses "Ask the lecturer"
    Then an editable draft is shown and Q&A is unchanged
    When the student edits the draft and posts it
    Then exactly the edited text appears once in the lesson's Q&A

  Scenario: Another browser does not see the chat
    Given student "123456789" has a chat in lesson "L01" in one browser
    When the same Student ID is used in another browser
    Then the chat there is empty

  Scenario: Closing the lesson deletes chats and creates an anonymous summary
    Given 3 different students asked the tutor about the same topic in lesson "L01"
    When the lecturer closes the lesson
    Then all tutor chats of the lesson are deleted
    And the lecturer sees the topic with 3 students and the related slides
    And the summary contains no names, IDs or quoted messages

  Scenario: Too few students for a summary
    Given only 2 students used the tutor in lesson "L01"
    When the lecturer closes the lesson
    Then the summary status is "NOT_ENOUGH" and no AI request is made
```

---

## 7. Non-Functional Requirements (`REQ-NFR`)

| ID | Category | Measurable Target |
| :--- | :--- | :--- |
| **`REQ-NFR-01`** | **Concurrency & Performance** | Sustain 100+ simultaneous check-ins/votes/comments backed by PostgreSQL `UNIQUE` constraints + atomic `F()` operations with zero duplicate rows; non-AI/non-CV endpoints `< 300 ms` p95; local CPU CV headcount `< 5 s` on standard single classroom image. |
| **`REQ-NFR-02`** | **Bilingual UTF-8 / RTL** | Full Hebrew & English support across HTML templates (`dir="auto"`), JSON payloads, PostgreSQL text columns, UTF-8-BOM CSV (`\ufeff`), and `openpyxl` `.xlsx` workbooks. |
| **`REQ-NFR-03`** | **Portability & Deployment** | Container-only Docker runtime (`python:3.12-slim` + `postgres:16`); stateless Cloud Run compatible via `DB_HOST`/`DB_PORT`/`DB_NAME`/`DB_USER`/`DB_PASSWORD` (Cloud SQL Private IP, secrets from Secret Manager) or `DATABASE_URL` (local Compose), plus `SECRET_KEY` and `GEMINI_API_KEY` env vars; zero SQLite. |
| **`REQ-NFR-04`** | **Privacy & Error Contracts** | Classroom photos and temporary lecture audio/video files are deleted immediately after processing; all `/api/v1/*` error responses conform to RFC 9457 `application/problem+json`. |
| **`REQ-NFR-05`** | **Tutor Privacy** | No names or IDs from the app's records in AI requests; chat text is deleted when the lesson closes (specification bound: within 5 minutes); tutor chats are not registered in the Django admin; no summary shows a topic raised by fewer than 3 students. |
| **`REQ-NFR-06`** | **Tutor Load** | Target: with 30 students using the tutor at once, check-in and polls respond within 2 s. Each server process runs at most 32 tutor answers at a time and refuses further ones with `503` (`TUTOR_BUSY`). *Met in a local load test on 2026-12-31: under 0.1 s, and all 30 students got an answer (`specs/001-ai-tutor/evaluation.md`). Not tested on Cloud Run.* |
| **`REQ-NFR-07`** | **AI Time Limits** | Tutor answer or draft: 25 s in total, 12 s per attempt. Confusion summary: 60 s in total, shared by the first try and one retry. Lecture summary and homework grading: 240 s in total, 120 s per attempt. Target: at least 90% of tutor answers appear within 15 s *(not yet measured)*. |

---

## 8. UI & Classroom Presentation Requirements

1. **Projector Display View (`/session/<code>/projector/`):** High-contrast split layout readable from the back row of a lecture hall — large SVG QR code (`15s` countdown ring), crisp corner 4-digit PIN, live checked-in badge, active poll prompt/live bars, and top pinned/upvoted Q&A with author names and replies (no clutter).
2. **Mobile Student Portal (`/student/` hub, `/s/<code>/` & `/attend/<code>/`):** Student Hub (courses → lessons/homework) plus single-page tabbed session layout (`Check-In`, `Q&A (LIVE/OFFLINE)`, `AI Tutor` while the lesson is open, `Active Poll`, `Published Summary`, and the lesson files for download); homework opens at `/homework/<id>/student/`; sticky `Student ID` + `Full Name` bar auto-filled after first entry.
3. **Lecturer Control Center (`/lecturer/courses/...`):** Multi-teacher authenticated dashboard for roster CSV/XLSX upload, session creation/late-cutoff control, inline `Pending (Not on Roster)` approval/toggle table, single-photo headcount uploader & gap meter, Q&A moderation/resolution, 1-click preset & custom poll launcher, Gemini media summary editor/publisher + private Teaching-Quality Review panel, batch `0–100` homework cohort matrix, lesson file upload with the download warning, and the "What confused students" card (closing a lesson asks for confirmation because it deletes the tutor chats).
