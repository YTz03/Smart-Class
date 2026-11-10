# Software Requirements Specification (SRS) — SmartClass (To-Dos #4 & #5)

**Project:** SmartClass: Web-Based Classroom Teaching & AI Learning Tool  
**Standard:** IEEE 830 / Lecture 02a Specification Standard (Slides 5–11)  
**Version:** 1.1 (Unified Requirements & Use Case Specification)  
**Traces To:** [`docs/sow.md`](./sow.md) | **Traced By:** [`docs/sdd.md`](./sdd.md), [`docs/edd.md`](./edd.md), [`docs/stp-std.md`](./stp-std.md)  

---

## 1. Introduction

### 1.1 Purpose
This Software Requirements Specification (SRS) defines what **SmartClass** must do and how its actors interact with it to achieve their goals. Following **Lecture 02a (Slides 2, 5–11)**, this document unifies:
1. **System Context & Actor Goals** (UML Use Case Diagram).
2. **Formal Use Case Specifications** (`UC-01` through `UC-06`, UML Activity Flow, and Agile User Stories with Gherkin acceptance criteria).
3. **Testable Functional Requirements** (`REQ-*`) and **Measurable Non-Functional Requirements** (`NFR-*`) prioritized via **MoSCoW**.

### 1.2 Scope
SmartClass is a standalone, cloud-hosted (GCP Cloud Run), mobile-first web application for university classrooms. It addresses five core capabilities across two phases:
* **Phase 1 — Core Classroom Live Interaction (KISS MVP):**
  1. **Automatic Classroom Attendance & Spreadsheet Export (Main Feature):** 15-second rotating QR code with embedded cryptographic token (`?t=<token>`) + corner fallback 4-digit PIN, 1-tap/0-tap smartphone registration, and instant online/offline spreadsheet export (`.csv` and `.xlsx`).
  2. **Real-Time & Offline Comments / Suggestions Feed:** Student Q&A and suggestions tagged `LIVE` or `OFFLINE`, with atomic upvoting and lecturer moderation.
  3. **On-the-Spot (KISS) Instant Polls:** 1-click live comprehension polls with single-vote enforcement and real-time bar charts.
* **Phase 2 — AI / LLM Learning Suite:**
  4. **ML Class Video / Transcript Summary:** Automated structured summary generation from recorded lecture transcripts/media.
  5. **Deep LLM Homework Review & Peer Comparison:** Individual AI evaluation plus cohort-wide comparative analysis across student submissions.

### 1.3 Definitions, Acronyms, and Abbreviations
* **KISS:** Keep It Simple, Stupid — minimizing UI friction and architectural complexity.
* **HMAC Token:** 12-character hex digest derived via `HMAC-SHA256(secret_seed, session_code + ":" + time_bucket)` rotating every 15 seconds.
* **Grace Window:** Accepting both the current 15-second time bucket (`t`) and the immediately preceding 15-second bucket (`t-1`, total validity $\le 30\text{ s}$) so students scanning right before a screen refresh are never falsely rejected.
* **RFC 9457:** IETF Problem Details standard for structured JSON error responses (`type`, `title`, `status`, `detail`).
* **MoSCoW:** Requirement prioritization (**M**ust Have, **S**hould Have, **C**ould Have, **W**on't Have).

---

## 2. Overall Description

### 2.1 Product Perspective & System Boundary
SmartClass operates as a self-contained, containerized web application on **Google Cloud Run**. Per Ex2 Guideline #1, it has **zero dependency** on Moodle, Zoom APIs, or Ariel University's "מידע אישי".

### 2.2 User Classes and Characteristics (Actors)
1. **Student (`Primary Mobile Actor`):** Connects via a standard smartphone web browser (Safari/Chrome over 4G/5G or Wi-Fi). Needs zero-install, zero-password attendance check-in, a live Q&A/poll interface during class, and access to lecture summaries and homework feedback after class.
2. **Lecturer (`Primary Desktop/Projector Actor`):** Connects via a laptop browser projected onto the classroom screen. Needs 1-click session startup, a live rotating QR display, real-time attendance and poll visualizations, 1-click offline CSV/Excel downloads, and AI summary/homework cohort analytics.
3. **LLM / AI Engine (`External System Actor`):** Google Gemini API (backed by a deterministic local fallback engine) invoked by the backend to process lecture transcripts and compare homework submissions.

### 2.3 UML Use Case Diagram (Lecture 02a Slide 10 Standard)
The diagram below establishes the system boundary, actors, user goals, and `<<include>>` / `<<extend>>` relationships:

```mermaid
flowchart LR
    Student(["📱 Student"])
    Lecturer(["💻 Lecturer"])
    LLM(["🤖 LLM / AI Engine"])

    subgraph SmartClass["SmartClass System Boundary"]
        UC01(["UC-01: Mark Attendance Automatically<br/>(Rotating 15s QR Scan)"])
        UC01_Val(["Verify 15s HMAC Token & Grace Window"])
        UC01_Pin(["Enter Corner 4-Digit Fallback PIN"])
        UC02(["UC-02: Export Attendance Spreadsheet<br/>(Online/Offline CSV & Excel)"])
        UC03(["UC-03: Submit & Upvote Comments<br/>(Real-Time & Offline Q&A)"])
        UC04(["UC-04: Launch & Vote in Instant Poll<br/>(KISS Live Poll)"])
        UC05(["UC-05: Generate ML Class Video Summary"])
        UC06(["UC-06: Perform Deep LLM Homework Review<br/>& Cohort Comparison"])
    end

    Student --- UC01
    Student --- UC03
    Student --- UC04
    Student --- UC06

    Lecturer --- UC02
    Lecturer --- UC03
    Lecturer --- UC04
    Lecturer --- UC05
    Lecturer --- UC06

    UC01 -.->|"«include»"| UC01_Val
    UC01_Pin -.->|"«extend»<br/>[back-row camera cannot focus]"| UC01
    UC05 --- LLM
    UC06 --- LLM
```

### 2.4 Operating Environment & Constraints
* **Client Environment:** Mobile web browsers (`320px–430px` viewport) and desktop projector browsers (`1280px+` viewport).
* **Server Environment:** Containerized Python 3.12 runtime running **Django 5.2 LTS + Gunicorn** inside **Docker** (for both local container execution and **GCP Cloud Run**).
* **Database Environment:** **PostgreSQL 16** relational SQL database (`postgres:16` container in Docker Compose locally; **GCP Cloud SQL** in production via `DATABASE_URL`).
* **Constraints:**
  * **C-01 (Browser-Only):** No native mobile app installation permitted.
  * **C-02 (Container-Only Execution):** All builds, migrations, and tests run strictly inside Docker containers.
  * **C-03 (Implementable Design Only):** Every requirement and use case maps directly to implemented classes in [`docs/edd.md`](./edd.md).

---

## 3. System Features: Use Cases & Functional Requirements

Following **Lecture 02a (Slides 5–11)**, each feature module is specified first through its **Formal 6-Part Use Case(s)** (user goals and interaction flows) and immediately followed by its **Testable Functional Requirements (`REQ-*`)**.

---

### 3.1 Feature Module 1: Automatic Classroom Attendance & Spreadsheet Export (MAIN FEATURE)

#### `UC-01`: Mark Attendance Automatically via 15s Rotating QR Code
* **Actor:** Student (Primary), Lecturer (Projecting screen)
* **Preconditions:**
  1. Lecturer has created and activated a `LectureSession` (`is_active = True`).
  2. Projector screen displays the live QR code (rotating every 15s with embedded URL `/attend/<session_code>/?t=<token>`) and the small corner fallback widget (`Session Code + 4-digit PIN`).
* **Main Success Flow (Returning Student — Zero-Tap Check-In):**
  1. **Student** points their smartphone camera at the projected QR code and taps the browser link.
  2. **System** opens `/attend/<session_code>/?t=<token>` and reads the student's saved `student_id` and `student_name` from browser `localStorage` / signed cookie.
  3. **System** automatically submits `POST /api/v1/sessions/<session_code>/checkin/` with `student_id`, `student_name`, and `token`.
  4. **System** verifies that `token` matches either the current 15-second HMAC time bucket (`t`) or the preceding bucket (`t-1` grace window).
  5. **System** verifies the device-lock cookie is not bound to a different student for this session and inserts a new `AttendanceRecord` (`verification_method = 'QR_SCAN'`).
  6. **System** returns `201 Created`, sets a signed device cookie, displays **"✓ Marked Present"** on the phone, and updates the Lecturer Dashboard roster within 2 seconds.
* **Alternative & Error Flows:**
  * **2a. First-Time Student on Device (No Saved Identity):**
    * `2a.1` System displays a 2-field form (`Student ID`, `Full Name`) with the QR token pre-attached.
    * `2a.2` Student enters `Student ID` and `Full Name` and taps **"Register & Check In"** (1 tap).
    * `2a.3` System saves identity to `localStorage` and resumes at **Step 3**.
  * **1a. Back-Row Camera Cannot Focus (Corner 4-Digit PIN Fallback — `<<extend>>`):**
    * `1a.1` Student opens `/join` and enters the `Session Code` and `4-digit PIN` from the projector's corner widget.
    * `1a.2` System validates the 4-digit PIN against buckets `t` and `t-1`, sets `verification_method = 'MANUAL_PIN'`, and resumes at **Step 5**.
  * **4a. Expired QR Token / PIN (Forwarded Screenshot `> 30s` Old):**
    * `4a.1` Token matches neither bucket `t` nor `t-1`. System returns `HTTP 403 Forbidden` (RFC 9457 title: `"Attendance Token Expired"`).
  * **5a. Duplicate Check-In or Concurrent Race Condition:**
    * `5a.1` Database raises `IntegrityError` on `UniqueConstraint(session, student_id)`. System returns `HTTP 409 Conflict` (`"Already Checked In"`).
  * **5b. Buddy-Check-In Attempt (Same Phone Tries a Second Student ID):**
    * `5b.1` System detects signed device cookie bound to another `student_id` for this session and returns `HTTP 403 Forbidden` (`"Device Locked to Another Student"`).
* **Postconditions:** Exactly one `AttendanceRecord` exists for `(session, student_id)` in the database, and the student enters the Live Classroom Hub.

#### UML Activity Diagram for `UC-01` (Lecture 02a Slide 11 Standard)
```mermaid
flowchart TD
    Start((●)) --> Scan["Student scans 15s QR Code<br/>(or enters Corner 4-Digit PIN)"]
    Scan --> CheckActive{"[session active?]"}
    CheckActive -- "[closed]" --> ErrClosed["Return 409 Session Closed"] --> End1(((●)))
    CheckActive -- "[active]" --> CheckToken{"[token matches<br/>bucket t or t-1?]"}
    CheckToken -- "[expired / invalid]" --> ErrToken["Return 403 Token Expired<br/>Prompt re-scan"] --> End2(((●)))
    CheckToken -- "[valid]" --> CheckSaved{"[identity saved in<br/>phone browser?]"}
    CheckSaved -- "[first time]" --> PromptID["Show 2-field form<br/>(Student ID + Name) -> 1 Tap"] --> CheckDevice
    CheckSaved -- "[saved]" --> AutoSubmit["Auto-submit Check-In<br/>(0 Taps)"] --> CheckDevice
    CheckDevice{"[device cookie locked<br/>to another student?]"}
    CheckDevice -- "[locked to other ID]" --> ErrBuddy["Return 403 Device Locked"] --> End3(((●)))
    CheckDevice -- "[allowed]" --> InsertDB{"[INSERT AttendanceRecord<br/>Unique(session, student_id)]"}
    InsertDB -- "[duplicate]" --> Return409["Return 409 Already Checked In"] --> OpenHub
    InsertDB -- "[inserted]" --> Return201["Return 201 Created<br/>Set device lock cookie"] --> OpenHub["Open Live Classroom Hub<br/>& Update Lecturer Roster"] --> End4(((●)))
```

#### `UC-02`: Export Attendance Spreadsheet (Online & Offline)
* **Actor:** Lecturer
* **Preconditions:** Lecturer is viewing the Lecturer Dashboard for a `LectureSession`.
* **Main Success Flow:**
  1. **Lecturer** inspects the live online attendance table on the dashboard and clicks **"Download CSV"** or **"Download Excel (.xlsx)"**.
  2. **System** queries all `AttendanceRecord` rows for the session ordered by `checked_in_at`.
  3. **System** generates the spreadsheet in memory (UTF-8 with BOM `\ufeff` for CSV; styled worksheet via `openpyxl` for `.xlsx`).
  4. **System** streams `attendance_<session_code>.csv` or `.xlsx` to the lecturer's browser for offline use.
* **Alternative Flows:**
  * **2a. Zero Attendees Checked In:** System exports a valid spreadsheet containing the header row (`Student ID`, `Full Name`, `Session Code`, `Checked In At`, `Verification Method`) and zero data rows.
* **Postconditions:** Lecturer possesses an accurate offline spreadsheet ready for Excel/Google Sheets.

#### Functional Requirements for Module 1 (Attendance & Export)
| Req ID | Priority | Requirement Specification ("The system shall...") | Traces To | Verification |
| :--- | :---: | :--- | :---: | :--- |
| **REQ-ATT-01** | **Must** | The system shall allow a lecturer to create, activate, and close a `LectureSession` with a unique `session_code` and cryptographic `secret_seed`. | `UC-01` | `TC-ATT-01` |
| **REQ-ATT-02** | **Must** | While a `LectureSession` is active, the system shall generate a new `HMAC-SHA256` token (`12 hex chars`) and `4-digit numeric PIN` every **15 seconds**, embedding the token directly inside the projected QR code URL (`/attend/<session_code>/?t=<token>`) and displaying the manual join link + 4-digit PIN in a corner widget. | `UC-01` | `TC-ATT-02` |
| **REQ-ATT-03** | **Must** | The system shall accept an attendance token or 4-digit PIN if and only if it matches the current 15-second time bucket (`t`) or the immediately preceding bucket (`t-1`, total validity $\le 30\text{ s}$), rejecting expired/invalid tokens with `HTTP 403 Forbidden` in RFC 9457 format. | `UC-01` | `TC-ATT-03` |
| **REQ-ATT-04** | **Must** | When a student opens a valid QR URL on their smartphone, the system shall register their attendance upon submitting `student_id` and `student_name` on their first visit (saving identity in `localStorage` and a signed cookie), and shall **automatically submit check-in on page load (0 taps)** on subsequent scans. | `UC-01` | `TC-ATT-04` |
| **REQ-ATT-05** | **Must** | The system shall enforce a database-level `UniqueConstraint(session, student_id)` so duplicate or concurrent check-in requests for the same student return `HTTP 409 Conflict` without creating duplicate rows. | `UC-01` | `TC-ATT-05` |
| **REQ-ATT-06** | **Must** | The system shall bind a signed device cookie upon check-in and reject attempts from the same mobile browser session to check in a different `student_id` for the same `LectureSession` with `HTTP 403 Forbidden`. | `UC-01` | `TC-ATT-06` |
| **REQ-ATT-07** | **Must** | The system shall display a live-updating attendance roster on the Lecturer Dashboard and allow one-click offline export as both a **UTF-8-BOM CSV (`.csv`)** and a **Microsoft Excel (`.xlsx`)** file containing `Student ID`, `Full Name`, `Session Code`, `Checked In At`, and `Verification Method`. | `UC-02` | `TC-ATT-07` |

---

### 3.2 Feature Module 2: Real-Time & Offline Comments / Suggestions Feed

#### `UC-03`: Submit & Upvote Comments / Suggestions
* **Actor:** Student, Lecturer
* **Preconditions:** `LectureSession` exists.
* **Main Success Flow:**
  1. **Student** enters a question or suggestion in the **Q&A Feed** tab and taps **"Post"**.
  2. **System** validates non-empty text, tags `is_live = True` if `session.is_active == True` (or `is_live = False` if submitted offline after class), and saves the `Comment`.
  3. **System** displays the comment on the Lecturer Dashboard and student feeds within the 2-second polling cycle.
  4. **Students** tap **Upvote (▲)** on a comment; **System** executes an atomic database increment `F('upvotes') + 1`.
  5. **Lecturer** clicks **"Mark Resolved"** or **"Pin"** on the dashboard to moderate the feed.
* **Alternative Flows:**
  * **2a. Empty Comment Text:** System rejects whitespace-only payloads with `HTTP 422 Unprocessable Entity`.
* **Postconditions:** Comment is persisted with accurate `LIVE`/`OFFLINE` badge, upvote count, and moderation flags.

#### Functional Requirements for Module 2 (Comments & Suggestions)
| Req ID | Priority | Requirement Specification ("The system shall...") | Traces To | Verification |
| :--- | :---: | :--- | :---: | :--- |
| **REQ-COM-01** | **Must** | The system shall allow students to submit comments/suggestions to a `LectureSession`, automatically setting `is_live = True` when the session is active and `is_live = False` (`OFFLINE`) when closed. | `UC-03` | `TC-COM-01` |
| **REQ-COM-02** | **Must** | The system shall allow students to upvote comments, incrementing `Comment.upvotes` atomically at the database level (`F('upvotes') + 1`). | `UC-03` | `TC-COM-02` |
| **REQ-COM-03** | **Should** | The system shall allow the lecturer to toggle `is_resolved` and `is_pinned` on any comment. | `UC-03` | `TC-COM-03` |

---

### 3.3 Feature Module 3: On-the-Spot (KISS) Instant Classroom Polls

#### `UC-04`: Launch & Vote in an Instant Poll
* **Actor:** Lecturer (creates poll), Student (votes)
* **Preconditions:** `LectureSession` is active.
* **Main Success Flow:**
  1. **Lecturer** clicks a 1-click preset poll (or enters a custom question with 2–5 options) and clicks **"Launch Poll"**.
  2. **System** deactivates any prior active poll for the session and creates the new active `Poll` and `PollOption` records.
  3. **Student's** smartphone displays the active poll card within 2 seconds.
  4. **Student** taps an option; **System** inserts `PollVote` (`UniqueConstraint(poll, student_id)`) and atomically increments `PollOption.vote_count` inside a single transaction.
  5. **System** updates the live percentage bar charts on the Lecturer and Student screens.
* **Alternative Flows:**
  * **4a. Duplicate Vote Attempt:** Database `UniqueConstraint` blocks a second vote from the same `student_id` and returns `HTTP 409 Conflict` (`"Already Voted"`).
  * **4b. Poll Closed Before Vote Arrives:** System returns `HTTP 409 Conflict` (`"Poll Closed"`).
* **Postconditions:** Every participating student has at most one vote recorded, and option tallies match the exact count of `PollVote` rows.

#### Functional Requirements for Module 3 (Instant Polls)
| Req ID | Priority | Requirement Specification ("The system shall...") | Traces To | Verification |
| :--- | :---: | :--- | :---: | :--- |
| **REQ-POL-01** | **Must** | The system shall allow the lecturer to create and activate an on-the-spot `Poll` with a question and `2` to `5` `PollOption` choices (including 1-click preset templates). | `UC-04` | `TC-POL-01` |
| **REQ-POL-02** | **Must** | The system shall enforce `UniqueConstraint(poll, student_id)` on `PollVote`, increment `PollOption.vote_count` atomically, and return `HTTP 409 Conflict` on duplicate vote attempts. | `UC-04` | `TC-POL-02` |
| **REQ-POL-03** | **Must** | The system shall calculate and return real-time vote counts and percentages for each option within the 2-second polling cycle. | `UC-04` | `TC-POL-03` |

---

### 3.4 Feature Module 4: ML Class Video / Transcript Summary (Phase 2)

#### `UC-05`: Generate ML Summary for Recorded Class Video
* **Actor:** Lecturer (Primary), LLM Engine (Secondary)
* **Preconditions:** Lecturer has a class recording transcript or media text from Zoom, Meet, or Google Classroom.
* **Main Success Flow:**
  1. **Lecturer** pastes or uploads the lecture recording transcript into the session's **ML Video Summary** panel and clicks **"Generate ML Summary"**.
  2. **System** calls `AIService.summarize_lecture_video(transcript)`.
  3. **System** persists the resulting structured JSON (`executive_summary`, `key_concepts`, `action_items`) on `LectureSession.video_summary` and displays it to Lecturer and Students.
* **Alternative Flows:**
  * **2a. External LLM Timeout or Missing Key:** `AIService` degrades gracefully to the built-in extractive summarizer and returns `200 OK` with a valid structured summary (`NFR-REL-02`).
* **Postconditions:** `LectureSession.video_summary` is populated and accessible in the session hub.

#### Functional Requirements for Module 4 (ML Video Summary)
| Req ID | Priority | Requirement Specification ("The system shall...") | Traces To | Verification |
| :--- | :---: | :--- | :---: | :--- |
| **REQ-VID-01** | **Should** | The system shall allow the lecturer to upload or paste a class recording transcript/media text into a `LectureSession`. | `UC-05` | `TC-VID-01` |
| **REQ-VID-02** | **Should** | The system shall process the transcript via `AIService` to generate and persist a structured JSON summary (`executive_summary`, `key_concepts`, `action_items`). | `UC-05` | `TC-VID-02` |

---

### 3.5 Feature Module 5: Deep LLM Homework Review & Peer Comparison (Phase 2)

#### `UC-06`: Deep LLM Homework Review & Cohort Comparison
* **Actor:** Student (submits homework), Lecturer (triggers/views comparative evaluation), LLM Engine
* **Preconditions:** Lecturer has created a `HomeworkAssignment`.
* **Main Success Flow:**
  1. **Students** submit their homework solutions (`HomeworkSubmission`) via the web app.
  2. **Lecturer or Student** triggers **"Run Deep AI Review & Peer Comparison"**.
  3. **System** passes all submissions for the assignment to `AIService.review_and_compare_homework()`.
  4. **System** updates each `HomeworkSubmission` with personalized feedback (`score`, `strengths`, `improvements`, `peer_standing`) and updates `HomeworkAssignment.cohort_comparison_summary` (`average_score`, `common_mistakes`, `standout_approaches`).
* **Postconditions:** Individual deep reviews and the class-wide comparison matrix are persisted and viewable.

#### Functional Requirements for Module 5 (Homework Review & Comparison)
| Req ID | Priority | Requirement Specification ("The system shall...") | Traces To | Verification |
| :--- | :---: | :--- | :---: | :--- |
| **REQ-HW-01** | **Should** | The system shall allow a lecturer to create a `HomeworkAssignment` and allow students to submit a `HomeworkSubmission` (`student_id`, `student_name`, `content`). | `UC-06` | `TC-HW-01` |
| **REQ-HW-02** | **Should** | The system shall evaluate each `HomeworkSubmission` via `AIService` and compare it against all peer submissions for the same assignment, persisting both individual feedback and a cohort comparison summary. | `UC-06` | `TC-HW-02` |

---

## 4. Agile User Stories & Gherkin Acceptance Criteria (Lecture 02a Slide 8)

* **`US-01` (Zero-Tap QR Attendance):** *As a student arriving in class, I want to scan the projected 15s rotating QR code and have my attendance marked automatically so that I don't waste time typing codes.*
  ```gherkin
  Given an active LectureSession "CS101" with current 15s token "1a4b8f3791a7"
  And a student with saved identity (student_id="318920100", name="Dana Levi") on their phone
  When the student scans the QR code opening "/attend/CS101/?t=1a4b8f3791a7"
  Then the system automatically records their attendance with method "QR_SCAN"
  And the student sees "✓ Marked Present" in under 3 seconds
  ```
* **`US-02` (Blocking Forwarded WhatsApp Screenshots):** *As a lecturer, I want QR tokens and corner PINs to expire after 30 seconds (current 15s bucket + 15s grace window) so absent students cannot check in from home.*
  ```gherkin
  Given an active LectureSession "CS101" at time bucket T=100
  When a student attempts to check in using a token generated at time bucket T=97 (45 seconds old)
  Then the system rejects the request with HTTP 403 Forbidden and RFC 9457 title "Attendance Token Expired"
  ```
* **`US-03` (Instant Offline Spreadsheet Export):** *As a lecturer, I want to download the attendance list as a CSV or Excel file with one click so I have an offline record.*
  ```gherkin
  Given LectureSession "CS101" has 35 checked-in students
  When the lecturer clicks "Download CSV" or "Download Excel (.xlsx)"
  Then the browser downloads a valid spreadsheet containing all 35 rows within 500 ms
  ```
* **`US-04` (Instant Classroom Poll):** *As a lecturer, I want to launch a 1-click poll that pops up on students' phones so I can gauge comprehension live.*
  ```gherkin
  Given an active Poll "Do you understand Sequence Diagrams?"
  When a student taps "Yes" on their phone
  Then the option vote count increments atomically by 1 and a duplicate vote returns HTTP 409 Conflict
  ```
* **`US-05` (Comparative Homework AI Review):** *As a lecturer and student, I want an LLM to review homework submissions and compare them across the class so common mistakes and standout solutions are highlighted.*
  ```gherkin
  Given 3 students have submitted solutions to HomeworkAssignment "Ex2 OOD Design"
  When the comparative AI review is triggered
  Then each submission receives a score, strengths, improvements, and peer standing
  And the assignment dashboard displays the cohort average, common mistakes, and standout approaches
  ```

---

## 5. External Interfaces & Non-Functional Requirements (NFRs)

### 5.1 External Interface Requirements
* **UI-01 (Projector Dashboard View — HTML5 + Bootstrap 5):** High-contrast responsive desktop interface built with HTML5 and Bootstrap 5 displaying the rotating SVG QR code (`>= 280x280 px`), 15s countdown progress bar, corner PIN widget, live attendance table, 1-click CSV/XLSX export buttons, live poll progress bars, and Q&A feed.
* **UI-02 (Student Mobile View — HTML5 + Bootstrap 5):** Responsive mobile-first Bootstrap 5 viewport (`320px–430px` width) with large touch targets, auto-filled saved `student_id`/`student_name`, and tabbed/card navigation for Attendance Status, Live Polls, Q&A Feed, Video Summary, and Homework Review.
* **API-01 (REST JSON & RFC 9457 Errors):** All JSON API endpoints under `/api/v1/` return standard HTTP status codes (`200`, `201`, `400`, `403`, `404`, `409`, `422`) with error bodies formatted per **RFC 9457 Problem Details**.

### 5.2 Measurable Non-Functional Requirements (Lecture 02a Slide 6 Standard)
| NFR ID | Category | Measurable Requirement Specification | Target Threshold |
| :--- | :--- | :--- | :--- |
| **NFR-PERF-01** | **Performance** | 95% of `POST /api/v1/sessions/<code>/checkin/` requests shall complete within **250 ms** under **70 parallel requests**. | $\text{p95} < 250\text{ ms}$ |
| **NFR-PERF-02** | **Performance** | Generating and downloading a 200-student CSV or Excel (`.xlsx`) attendance spreadsheet shall complete within **500 ms**. | $< 500\text{ ms}$ |
| **NFR-REL-01** | **Concurrency** | Under 50 simultaneous identical check-in requests for the same `(session, student_id)`, the database shall commit **exactly 1 record** and return `HTTP 409 Conflict` for the other 49. | $0$ duplicates |
| **NFR-REL-02** | **Resilience** | If the external LLM API times out (`> 8 seconds`) or is unconfigured, `AIService` shall degrade gracefully to the local analyzer and return `200 OK` rather than `HTTP 500`. | $0$ unhandled `500`s |
| **NFR-USA-01** | **Usability (KISS)** | A returning student scanning the QR code shall check in with **0 manual taps** in **$< 3\text{ seconds}$**; a first-time student shall complete check-in in **$\le 2$ fields and 1 tap** in **$\le 15\text{ seconds}$**. | $<3\text{ s}$ repeat / $\le 15\text{ s}$ first |
| **NFR-SEC-01** | **Security** | Any QR token or 4-digit PIN older than two 15-second time buckets (`> 30 seconds`) shall be rejected with `100%` certainty (`HTTP 403`). | $100\%$ rejection $>30\text{ s}$ |
