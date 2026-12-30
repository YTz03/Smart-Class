# Smart Class — Web-Based Teaching & AI Assessment Tool

**Course:** Introduction to Software Engineering (OOP/OOD), Ariel University  
**Lecturer:** Prof. Boaz Ben-Moshe  
**Assignment:** Ex2 — *Vibe Coding & Deep Designing: Web-Based Teaching Tool*  
**Submission Deadline:** 25/11/2026  

---

## Problem & Scope

**Smart Class** is a standalone, container-native Django web application that reduces classroom operational friction for university lecturers and students—without requiring Moodle, Zoom APIs, "מידע אישי", or native mobile apps.

### Core Functional Scope (Parts 1–6, Student Hub + AI Tutor)

1. **Roles, Course Rosters & Part 1 — Attendance & Photo Headcount:**
   - **Multi-Teacher Accounts:** Authenticated lecturers sign in to own courses, upload mandatory `.csv`/`.xlsx` student rosters (`Student ID`, `Full Name`), launch lectures, and moderate attendance.
   - **Zero-Password Student Check-In (`Student ID + Full Name`):** Students need no registration/password; submitting `Student ID` and `Full Name` saves identity locally for fast reuse.
   - **15s HMAC Rotating QR + 4-Digit PIN Fallback:** Projector QR URL (`/attend/<code>/?t=<token>`) and corner 4-digit PIN rotate every 15 seconds (`30s` total 1-bucket grace window; a student who scans the QR **without a saved Student ID + Full Name** gets one extra 15s bucket for the QR token → `45s` total, so typing the identity and clicking *Save ID* does not expire the scan), paired with a signed device-lock cookie (anti-buddy check-in without unreliable GPS). After a successful check-in the student sees *"Checked in successfully!"* for 10s before the 2s poll switches to *"You are already checked in…"*.
   - **Roster Match & Late Policy:** IDs on the roster approve automatically; unlisted IDs enter as `Pending (Not on Roster)` for 1-click lecturer approval or rejection. Configurable late cutoff marks late arrivals cleanly alongside manual toggles.
   - **Single-Photo Lecture-Hall Headcount:** Lecturers upload one classroom photo counted locally on CPU via **OpenCV + `YOLOv8n`/`YOLO11n` (`ONNX Runtime`)**, compare against QR check-ins, and **discard the photo bytes immediately** after storing only the integer count.
2. **Part 2 — Online & Exportable Attendance Spreadsheets:**
   - Interactive online table with search, status filters (`Present`, `Late`, `Absent`, `Not on Roster`), and inline Approve/Reject + status toggles.
   - Dual-scope **`UTF-8-BOM CSV`** & formatted **`.xlsx` (`openpyxl`)** downloads: **(a) Per-Lecture Sheet** and **(b) Full-Course Attendance Matrix (`%`)**, excluding rejected entries, flagging pending rows, and including a summary block with Photo Headcount & QR-vs-Photo Gap.
3. **Part 3 — Real-Time (`LIVE`) & Post-Class (`OFFLINE`) Q&A Feed:**
   - Tagged **`Question`** vs **`Suggestion`** stream with optional *"Post Anonymously to Peers"* masking (lecturer always sees real student identity), **1-level replies**, **"Mark as Answer / Resolved"**, pinning, and atomic upvotes, remaining open after lecture closure. The **projector view** shows each non-anonymous author's name (or `Anonymous Peer`) together with all replies.
4. **Part 4 — On-the-Spot (KISS) Survey Polls:**
   - 1-click presets (`Understanding Check`, `Pace Check`, `A/B/C/D`, `Yes/No`) plus custom `2–5` option survey polls (multiple sequential polls per lecture with `Session Poll History`), blind pre-vote option counts, and DB-enforced single-vote protection.
5. **Part 5 — Gemini Lecture Video & Transcript Summary + Private Lecturer Teaching Review:**
   - Accepts `.vtt`/`.srt`/`.txt` transcripts, raw text, or `.mp4`/`.m4a`/`.mp3` recordings; processed exclusively via **Google Gemini (default `gemini-3.5-flash-lite`, configurable via `GEMINI_MODEL`; automatic retry/fallback to `gemini-3.5-flash` → `gemini-3.1-flash-lite` on 503/429/404)** into two outputs in one pass:
     - **Student Material Summary (`DRAFT` → `PUBLISHED`):** 4-section editable draft (Executive Summary, Key Technical Concepts, Topic Timeline, Next-Class Action Items) reviewed by the lecturer before publishing to students.
     - **Private Lecturer Teaching-Quality Review (`teaching_review`, lecturer-only):** constructive review of the lesson delivery covering overall teaching assessment, what went well, what did not go well / areas to improve, and concrete actionable recommendations for the next lecture—stored separately and **never exposed to students**.
6. **Part 6 — Batch Homework Review (`0–100`) & Anonymized Peer Insights:**
   - Dual submission via **public GitHub repository URL** or code/file upload; lecturer triggers **batch cohort evaluation** via **Google Gemini** (same model chain as Part 5), issuing each student a **`0–100` numeric score**, focused qualitative feedback paragraph, and anonymized class comparison (no peer code/identity leakage) alongside a full unmasked lecturer cohort matrix. Lecturers can attach a PDF/PPTX assignment document; when it has no explicit rubric, Gemini first derives a 100-point rubric and applies it to every student. Mistakes shared by 2+ submissions are reported as class-wide (*"most students in the class made the same mistake on Question X"*), individual ones stay individual.
   - **Deadlines:** assignments have an optional future-only due date + time (past-due submissions are rejected); lecturers can edit/delete assignments, and students can delete and resubmit their own submission before the deadline.
7. **Student Hub (`/student/`):** two-level passwordless navigation — enter Student ID once, see your courses, then each course's lessons (live/past, published summaries) and homework (`/student/courses/<id>/`). After the ID is entered, the server trusts only a signed cookie and ignores IDs sent in requests.
8. **Part 7 — AI Tutor inside every live lesson (course project extension):**
   - **Lesson files:** the lecturer adds PDF or PowerPoint files once. Students can download them, and a warning next to the upload says so.
   - **Ask anything about the lesson:** students ask free questions in Hebrew or English, with nothing to upload or explain. The tutor answers only from the lesson files, in simpler words, and shows the slide or page. It says so when the files do not cover a question. Limit: 30 messages a day per student.
   - **Ask the lecturer:** the tutor drafts a question from the chat, and it is posted to Q&A only after the student edits and approves it.
   - **What confused students:** when the lesson closes, all chats are deleted and the lecturer gets an anonymous list of topics that at least 3 students asked about.
   - **Why not just ChatGPT?** It already has the right slides, points to the exact slide, leads back to the lecturer, and shows the lecturer what to explain again.

---

## Run It

You need Docker and a `.env` file (copy `.env.example`) with a `GEMINI_API_KEY`.

```bash
docker compose up --build -d
```

```bash
docker compose exec web python manage.py seed_demo
```

Open http://localhost:8000. `seed_demo` prints the demo lecturer login, and lesson `DEMO26` has slides ready for the tutor. If port 8000 is busy, set `WEB_PORT` in `.env`.

```bash
docker compose exec web python -m pytest -q
```

`DEBUG` is off unless Compose turns it on for local work. Without `DEBUG`, the app needs its own `SECRET_KEY` to start. Package versions are locked in `requirements.txt`, which is generated from `requirements.in`.

---

## Technology Stack

- **Runtime & Deployment:** Docker & Docker Compose (`python:3.12-slim` + `postgres:16`); cloud deployment on **GCP Cloud Run** + **GCP Cloud SQL (PostgreSQL 16, Private IP)** (`DB_HOST`/`DB_PORT`/`DB_NAME`/`DB_USER`/`DB_PASSWORD` via Secret Manager; `DATABASE_URL` is used for local Compose). Zero local `.venv` or SQLite. Lecturer accounts are created by an administrator (public self-registration is disabled); Django admin lives at `/management-dashboard/`.
- **Backend & Web UI:** Python 3.12, **Django 5.2 LTS**, `psycopg 3`, Gunicorn 27, WhiteNoise 6, HTML5 + Bootstrap 5 + 2-second JSON polling.
- **Vision & Document Engine:** `opencv-python-headless` + `onnxruntime` (`YOLOv8n`/`YOLO11n` ONNX), `qrcode`, `openpyxl`, `pypdfium2` (PDF text) and `python-pptx`.
- **AI & Repo Inspection:** Google Gemini API (`google-genai` / default `gemini-3.5-flash-lite` with fallback to `gemini-3.5-flash` / `gemini-3.1-flash-lite` — exclusive AI backend) + read-only GitHub REST API / shallow fetch.

---

## Documentation Index

| Document | Description | Assignment Item |
| :--- | :--- | :--- |
| [Technical Tools Report](./docs/tools.md) | Stack rationale, container-only policy & verified Docker spikes (Core, OpenCV/ONNX, GitHub, Gemini SDK) | To-Do #3 |
| [Statement of Work (SoW)](./docs/sow.md) | Scope (Parts 1–7), exclusions, 12-item schedule & risk register | To-Do #4 |
| [Software Requirements Specification (SRS)](./docs/srs.md) | Integrated Use Cases (`UC-01`..`08`), `REQ-*` catalog, Gherkin scenarios & NFRs | To-Do #5 & #6 |
| [Software Design Document (SDD)](./docs/sdd.md) | C4 Levels 1–3, modular OOP services, container topology & ADRs | To-Do #7 |
| [Engineering Design Document (EDD)](./docs/edd.md) | UML Class Diagram, core algorithms, sequence/state diagrams & `/api/v1/` API | To-Do #8 |
| [Test Plan & Descriptions (STP / STD)](./docs/stp-std.md) | Docker PostgreSQL test strategy, class-mapped tests & 100% RTM | To-Do #9 |
| [AI Tutor specification](./specs/001-ai-tutor/spec.md) | Spec Kit files of the extension: specification, plan, contracts and tasks | Course project |
| [AI Tutor evaluation](./specs/001-ai-tutor/evaluation.md) | Load test, checks, and what still has to be measured | Course project |

---

## AI Tutor: Results So Far

| What | Result (2026-12-31) |
| :--- | :--- |
| Automated tests | 261 passing in Docker, plus 5 optional live Gemini tests |
| 30 students using the tutor at once (local test, fake AI that waits 10 seconds) | All 30 answered; check-in and polls under 0.1 seconds |
| Live Gemini tests of the tutor and the summary | Passed |
| Answer quality on real course slides | **Not measured yet** |
| Trial with at least 5 students | **Not done yet** |

## Known Limitations

- **No student login:** anyone who knows a roster ID can identify as that student. They cannot open that student's tutor chat from another browser.
- **AI can be wrong:** answers are labelled and show their slide, but correctness has to be judged on real slides.
- **Names typed by students:** the app does not send its recorded names or IDs to Gemini, but a name typed in a question or written inside homework can still be sent. Use a paid Gemini project with real students.
- **Scanned files** and pictures without text cannot be read.
- **Homework grades** are published to students without the lecturer's approval, and after a resubmission the old grade stays until the next evaluation.
- **Cloud Run:** this version has not been tested there. It needs its own `SECRET_KEY` and instance-based billing, so the closing summary can finish.

---

## Ex2 Assignment Checklist (12 Items)

- [x] **1.** Create repository, define problem & scope (`README.md`)
- [x] **2.** Submit registration form *(completed externally)*
- [x] **3.** Technical-related tools report & real-life spikes ([tools.md](./docs/tools.md))
- [x] **4.** Statement of Work ([sow.md](./docs/sow.md))
- [x] **5.** Software Requirements Specification ([srs.md](./docs/srs.md))
- [x] **6.** Main Use Cases *(integrated inside [srs.md](./docs/srs.md))*
- [x] **7.** Main software components ([sdd.md](./docs/sdd.md))
- [x] **8.** Low-level class diagrams, sequence diagrams & API contracts ([edd.md](./docs/edd.md))
- [x] **9.** Testing strategy & traceability matrix ([stp-std.md](./docs/stp-std.md))
- [x] **10.** Implement & test the containerized Django + PostgreSQL 16 web app (`smartclass/`, `classroom/`, `Dockerfile`, `docker-compose.yml` — 261 `pytest` tests passing + 5 opt-in live-Gemini tests in Docker, including the AI tutor)
- [ ] **11.** Perform 10-minute live demo in class (~25/11/2026)
- [ ] **12.** Finalize conclusion & results write-up
