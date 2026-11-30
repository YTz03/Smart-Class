# Smart Class — Statement of Work (SoW)

**Project:** Smart Class — Web-Based Classroom Engagement & AI Assessment Tool
**Course:** Introduction to Software Engineering (OOP/OOD), Ariel University
**Lecturer:** Prof. Boaz Ben-Moshe
**Submission Deadline:** 25/11/2026
**Document Role:** Assignment Ex2 To-Do #4 (*Statement of Work*)

---

## 1. Executive Summary & Objectives

**Smart Class** is a standalone, mobile-friendly Django web application built for university lectures. It solves five recurring classroom friction points—fraud-resistant attendance verification, attendance auditing/reporting, low-friction student Q&A, live pulse polling, lecture recording summarization, and cohort-aware homework feedback—without requiring external LMS integrations or native mobile installations.

Core architectural principles:
1. **KISS First:** Zero external accounts for students (frictionless ID + Full Name entry), single projector dashboard + mobile web view, and container-only Docker execution (`python:3.12-slim` + `PostgreSQL 16`).
2. **Design Only What Can Be Implemented:** Every component, entity, and workflow specified across `docs/` maps 1-to-1 to the implemented Django application and test suite.
3. **Privacy by Design:** Classroom verification photos are processed locally in memory and immediately deleted (only integer headcounts persist); student homework peer comparisons never reveal classmates' identities or source code; and the lecturer's AI teaching-quality review is strictly private and never exposed to students.

---

## 2. Scope of Work & Functional Deliverables

### Foundation: Roles, Authentication & Course Rosters
- **Teacher / Lecturer Accounts:** Standard authenticated Django accounts (`django.contrib.auth`) provisioned by an administrator (public self-registration disabled; Django admin at `/management-dashboard/`). Lecturers sign in to create/manage courses, upload rosters, launch sessions, review attendance/headcounts, moderate Q&A, run polls, draft/publish AI summaries, and trigger batch homework reviews.
- **Course Roster Ingestion (Course Start):** Each course requires an uploaded roster (`.csv` or `.xlsx`) containing at least **`Student ID`** and **`Full Name`**. Lecturers may also add/update entries manually.
- **Zero-Password Student Identity:** Students do not register passwords. When scanning a QR/URL or accessing Q&A/Polls/Homework, every student submits **both `Student ID` and `Full Name`** regardless of roster presence (persisted client-side via `localStorage` + signed cookie for instant reuse). Matching against the course roster strictly keys on **`Student ID`**.
- **Student Hub:** `/student/` lists the student's courses (after entering their Student ID once) and `/student/courses/<id>/` lists that course's lessons and homework.

### Part 1: Attendance Marking & Photo Headcount Verification
- **Rolling 15s QR + 4-Digit PIN Fallback:** Live projector endpoint generates a server-side SVG QR (`/attend/<code>/?t=<hmac_token>`) and a compact corner 4-digit PIN rotating every **15 seconds**, accepting a **1-bucket grace window (30 seconds total)** to tolerate camera focus delay; a student scanning the QR **without a saved Student ID + Full Name** gets one extra 15s bucket for the QR token (**45 seconds total**) so entering their identity does not expire the scan.
- **Anti-Cheat Without Geolocation:** Signed device-lock cookie limits each browser/device to one `Student ID` check-in per lecture session (preventing friend proxy check-ins without unreliable indoor GPS).
- **Roster Matching & Late Policy:**
  - ID on course roster -> status **`Approved`** automatically (`Present` or `Late`).
  - ID *not* on course roster -> accepted and flagged **`Pending (Not on Roster)`** so the lecturer can approve (and optionally add to roster) or reject in 1 click.
  - Configurable **Late Cutoff** time marks post-cutoff check-ins as **`Late`** while keeping check-in open until the session ends; lecturers can also manually toggle `Present` / `Late` / `Absent`.
- **Single-Photo Lecture-Hall Headcount:** Lecturer uploads a single classroom photo from phone/laptop. Local CPU computer vision (**OpenCV + `YOLOv8n` / `YOLO11n` via `ONNX Runtime`**) detects seated/standing people, returns an integer count, lets the lecturer adjust manually if partially occluded, and **discards the photo bytes immediately** after counting.

### Part 2: Online & Exportable Attendance Spreadsheets
- **Interactive Online Attendance Table:** Displays `Pending Approval`, `Approved`, and `Rejected` records with live search (`ID`/`Name`), status filters (`All`, `Present`, `Late`, `Absent`, `Not on Roster`), and inline 1-click **Approve / Reject** and **Present / Late / Absent** controls.
- **Dual-Scope Exports (`UTF-8-BOM CSV` & Formatted `.xlsx` via `openpyxl`):**
  - **Per-Lecture Sheet:** Date, Session Title, Enrolled Student rows, `Approved` + clearly flagged `Pending (Not on Roster)` rows (excluding `Rejected` rows), and a **Session Summary Block** (Total Enrolled, Present/Late/Absent counts, Photo Headcount, QR vs. Photo Match Gap).
  - **Full-Course Attendance Matrix:** Cumulative grid of all enrolled students across every closed/completed lecture column plus overall attendance percentage (`%`).

### Part 3: Real-Time & Offline Q&A Feed
- **Dual-Tag Stream:** Students submit comments tagged as **`Question`** or **`Suggestion`**.
- **Optional Peer Anonymity:** Students may toggle **"Post Anonymously to Peers"** (hides their name from fellow students while always recording verified `Student ID` and `Full Name` for the lecturer).
- **Threaded 1-Level Replies & Resolution:** Peers or the lecturer can post 1-level replies; the lecturer can click **"Mark as Answer / Resolved"**, pin important items, hide/delete inappropriate comments, and students can upvote (`F('upvotes') + 1`).
- **Seamless Live -> Offline Continuity:** Session Q&A displays a **`LIVE`** badge during class and remains open post-lecture with an **`OFFLINE`** badge for asynchronous homework and exam questions. The projector shows pinned/upvoted items with author names and replies.

### Part 4: On-the-Spot (KISS) Polls
- **Survey-Only Live Polling (No Quiz Grading):**
  - **1-Click Presets:** `Understanding Check`, `Pace Check`, `A/B/C/D`, `Yes/No`.
  - **Custom Polls:** Free-text prompt with **2 to 5** options.
- **Sequential Poll Lifecycle:** Multiple polls can be launched per session (strictly **one active poll at a time**); prior closed polls move to a **Session Poll History** tab.
- **Anti-Bias Visibility & Uniqueness:** Live distribution bars remain hidden from students until they vote (or the lecturer closes the poll); enforced by database `UniqueConstraint(poll, student_id)`.

### Part 5: ML Class Video & Transcript Summarizer + Private Lecturer Teaching Review
- **Multi-Format Input:** Accepts lecture transcripts (`.vtt`, `.srt`, `.txt`), direct text paste, OR audio/video files (`.mp4`, `.m4a`, `.mp3`).
- **Google Gemini API Exclusive (default `gemini-3.5-flash-lite`, fallback `gemini-3.5-flash` → `gemini-3.1-flash-lite` on 503/429/404):** Generates two structured outputs from the lecture content in a single pass:
  1. **Student Material Summary (4 parts):** *(1) Executive Summary, (2) Key Technical Concepts & Definitions, (3) Topic Timeline / Segments, (4) Next-Class Action Items*.
  2. **Private Lecturer Teaching-Quality Review:** *(1) Overall Teaching Assessment, (2) What Went Well (Strengths), (3) Areas for Improvement (What Was Not So Good), (4) Actionable Recommendations for Next Lecture*.
- **Draft & Publish Gate + Strict Privacy Boundary:** The 4-part material summary is saved as a **`DRAFT`** for lecturer editing before clicking **"Publish to Students"**. The **Teaching-Quality Review** is stored separately (`LectureSession.teaching_review`), visible **only** on the lecturer's dashboard, and never published or sent to students.

### Part 6: Deep LLM Homework Review & Peer Comparison
- **Dual Student Submission:** Students submit either a **public GitHub repository URL** (fetched and filtered via GitHub REST API / shallow fetch) OR direct code/text/file upload.
- **Batch Comparative Evaluation:** After submissions are collected, the lecturer triggers a **batch analysis** via Google Gemini API (same model chain as Part 5) across the class cohort.
- **0–100 Numeric Grading & Qualitative Feedback:** Each submission receives a **`0–100` integer score**, a focused qualitative feedback paragraph (strengths, gaps, specific suggestions), and anonymized cohort standing. If the assignment document has no explicit rubric, Gemini derives a 100-point rubric first and applies it to all students; mistakes shared by 2+ students are flagged as class-wide ("most students in the class made the same mistake…").
- **Deadlines & Management:** Optional future-only due date + time per assignment (late submissions blocked); lecturers can edit/delete assignments and attach PDF/PPTX instructions; students can delete and resubmit their own submission.
- **Privacy Partitioning:** Students see only their own score, feedback, and anonymized comparative insights (e.g., approach percentages); lecturers see the full unmasked comparative cohort matrix.

---

## 3. Out of Scope (Explicit Exclusions)

To prevent scope creep and honor Ex2 constraints, the following are strictly **out of scope**:
1. Integrations with **Moodle**, **Zoom APIs**, or university **"מידע אישי"** portals.
2. Native iOS/Android mobile apps or offline PWA sync queues.
3. GPS / IP geofencing attendance checks.
4. Local/deterministic mock LLM fallback generators (Gemini API is the sole AI backend).
5. Permanent archival of uploaded lecture-hall photos or video files after processing.
6. Automated unit-test execution sandboxes inside student-submitted GitHub repos (Gemini evaluates fetched repository code statically/semantically).

---

## 4. Deliverables & Alignment with Assignment Ex2 (12-Item Plan)

| Ex2 To-Do # | Deliverable Artifact | Repository / Submission Target | Status / Schedule |
| :---: | :--- | :--- | :--- |
| **1** | Repository, problem definition & scope | [README.md](../README.md) | Updated with finalized Parts 1–6 |
| **2** | Assignment registration form submission | Course Google Form | Submitted by team |
| **3** | Technical tools report (real-life spikes) | [tools.md](./tools.md) | Core stack verified; CV/Gemini/GitHub spikes scheduled pre-build |
| **4** | Statement of Work (SoW) | [sow.md](./sow.md) *(this file)* | Current Phase |
| **5** | Software Requirements Specification (SRS) | [srs.md](./srs.md) | Current Phase |
| **6** | Main Use Cases (integrated inside SRS) | [srs.md](./srs.md) | Current Phase |
| **7** | Software Design Document (SDD) | [sdd.md](./sdd.md) | Current Phase |
| **8** | Engineering Design Document (EDD) | [edd.md](./edd.md) | Current Phase |
| **9** | Test Plan & Test Descriptions (STP/STD) | [stp-std.md](./stp-std.md) | Current Phase |
| **10** | Implemented & tested KISS Django + Docker app | `smartclass/` & `classroom/` | Implemented (36 `pytest` tests passing + 3 opt-in live-Gemini tests verified live, in Docker) |
| **11** | Live 10-minute in-class demonstration | Deployed on GCP Cloud Run / Docker | Scheduled (~25/11/2026) |
| **12** | Final conclusion & results summary | Updated in `README.md` / submission | Post-demo completion |

---

## 5. Architecture & OOP Design Commitments

- **Modular OOP Service Layer:** Domain logic is encapsulated into cohesive services separated from Django HTTP views: `RosterService`, `AttendanceTokenService`, `AttendanceRegistrationService`, `PhotoHeadcountService`, `SpreadsheetExportService`, `ClassroomInteractionService`, `GeminiAIService`, and `GitHubRepoService`.
- **Target Deployment Topology:** Stateless Docker container (**GCP Cloud Run**) backed by managed **PostgreSQL 16** (**GCP Cloud SQL, Private IP**, credentials via `DB_HOST`/`DB_PORT`/`DB_NAME`/`DB_USER`/`DB_PASSWORD` from Secret Manager); identical topology mirrored locally via Docker Compose (`python:3.12-slim` + `postgres:16`, `DATABASE_URL`).
- **Standardized Error Contracts:** All JSON API errors return **RFC 9457 Problem Details** (`application/problem+json`).

---

## 6. Risk Register & Mitigations

| ID | Risk | Impact | Likelihood | Concrete Mitigation |
| :--- | :--- | :--- | :--- | :--- |
| **R-01** | Proxy QR check-in (sharing QR photo via messaging app) | Compromised attendance integrity | Medium | 15s HMAC rotating QR URL + `30s` total 1-bucket grace window (`45s` for QR without saved identity) + signed browser cookie locking 1 `Student ID` per device per session + **Photo Headcount vs. QR Check-in gap alert**. |
| **R-02** | Classroom photo occlusion / lighting reduces CV headcount accuracy | Under-counted students behind laptops/desks | Medium | Run `YOLOv8n`/`YOLO11n` ONNX container spike on real podium photos beforehand, expose confidence/manual-adjustment input beside the automatic integer count, and keep raw QR list unaffected. |
| **R-03** | Concurrent HTTP burst (100+ students scanning/voting simultaneously) | Race conditions, duplicate check-ins/votes | High | PostgreSQL `UNIQUE` constraints (`(session, student_id)`, `(poll, student_id)`), `F()` atomic upvote/vote increments, and `psycopg 3` + Gunicorn multi-worker pool. |
| **R-04** | Google Gemini API quota limit, network timeout, or large media payload | Summary or batch homework job fails mid-request | Medium | Explicit HTTP timeouts, file-size validation before upload, bounded retry with exponential backoff, and clean **RFC 9457 Problem Details (`503` / `504`)** reporting to the lecturer so jobs can be safely retried without corrupting partial state *(no synthetic fallback content)*. |
| **R-05** | Student enters wrong `Student ID` / typo on unauthenticated check-in | Check-in lands in `Pending` or fails roster match | Medium | Enforce `Student ID` + `Full Name` fields together, persist verified identity in `localStorage` + signed cookie after first scan, and let the lecturer approve/link/reject flagged `Not on Roster` entries inline. |
| **R-06** | GitHub repo URL is private, deleted, huge (monorepo/node_modules), or rate-limited | Homework batch review crashes or exceeds token budget | Medium | Pre-flight GitHub URL validation returning Problem Details on `404`/`403`, skip binary/vendor directories, cap source-file bytes per repo, and persist per-submission error status without failing the whole batch. |

---

## 7. Acceptance Criteria (Definition of Done)

The project is complete when:
1. `docker compose up --build` boots PostgreSQL 16 and Django 5.2 LTS cleanly from a clean slate with zero manual local `.venv` steps.
2. Every `REQ-*` in [srs.md](./srs.md), every class/method in [edd.md](./edd.md), and every `TC-*` in [stp-std.md](./stp-std.md) maps 1-to-1 and passes automated pytest/Django test suites inside Docker.
3. All six classroom features execute live end-to-end with real PostgreSQL persistence, real local OpenCV+YOLO ONNX headcount, real `.csv`/`.xlsx` downloads, and real Google Gemini API calls for media summary and GitHub/file batch `0–100` homework evaluation.
