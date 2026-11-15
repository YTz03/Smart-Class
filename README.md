# Smart Class — Web-Based Teaching & AI Assessment Tool

**Course:** Introduction to Software Engineering (OOP/OOD), Ariel University  
**Lecturer:** Prof. Boaz Ben-Moshe  
**Assignment:** Ex2 — *Vibe Coding & Deep Designing: Web-Based Teaching Tool*  
**Submission Deadline:** 25/11/2026  

---

## Problem & Scope

**Smart Class** is a standalone, container-native Django web application that reduces classroom operational friction for university lecturers and students—without requiring Moodle, Zoom APIs, "מידע אישי", or native mobile apps.

### Core Functional Scope (Finalized Parts 1–6)

1. **Roles, Course Rosters & Part 1 — Attendance & Photo Headcount:**
   - **Multi-Teacher Accounts:** Authenticated lecturers sign in to own courses, upload mandatory `.csv`/`.xlsx` student rosters (`Student ID`, `Full Name`), launch lectures, and moderate attendance.
   - **Zero-Password Student Check-In (`Student ID + Full Name`):** Students need no registration/password; submitting `Student ID` and `Full Name` saves identity locally for fast reuse.
   - **15s HMAC Rotating QR + 4-Digit PIN Fallback:** Projector QR URL (`/attend/<code>/?t=<token>`) and corner 4-digit PIN rotate every 15 seconds (`30s` total 1-bucket grace window), paired with a signed device-lock cookie (anti-buddy check-in without unreliable GPS).
   - **Roster Match & Late Policy:** IDs on the roster approve automatically; unlisted IDs enter as `Pending (Not on Roster)` for 1-click lecturer approval or rejection. Configurable late cutoff marks late arrivals cleanly alongside manual toggles.
   - **Single-Photo Lecture-Hall Headcount:** Lecturers upload one classroom photo counted locally on CPU via **OpenCV + `YOLOv8n`/`YOLO11n` (`ONNX Runtime`)**, compare against QR check-ins, and **discard the photo bytes immediately** after storing only the integer count.
2. **Part 2 — Online & Exportable Attendance Spreadsheets:**
   - Interactive online table with search, status filters (`Present`, `Late`, `Absent`, `Not on Roster`), and inline Approve/Reject + status toggles.
   - Dual-scope **`UTF-8-BOM CSV`** & formatted **`.xlsx` (`openpyxl`)** downloads: **(a) Per-Lecture Sheet** and **(b) Full-Course Attendance Matrix (`%`)**, excluding rejected entries, flagging pending rows, and including a summary block with Photo Headcount & QR-vs-Photo Gap.
3. **Part 3 — Real-Time (`LIVE`) & Post-Class (`OFFLINE`) Q&A Feed:**
   - Tagged **`Question`** vs **`Suggestion`** stream with optional *"Post Anonymously to Peers"* masking (lecturer always sees real student identity), **1-level replies**, **"Mark as Answer / Resolved"**, pinning, and atomic upvotes, remaining open after lecture closure.
4. **Part 4 — On-the-Spot (KISS) Survey Polls:**
   - 1-click presets (`Understanding Check`, `Pace Check`, `A/B/C/D`, `Yes/No`) plus custom `2–5` option survey polls (multiple sequential polls per lecture with `Session Poll History`), blind pre-vote option counts, and DB-enforced single-vote protection.
5. **Part 5 — Gemini Lecture Video & Transcript Summary:**
   - Accepts `.vtt`/`.srt`/`.txt` transcripts, raw text, or `.mp4`/`.m4a`/`.mp3` recordings; processed exclusively via **Google Gemini (`gemini-3.5-flash-lite`)** into a 4-section **`DRAFT`** (Executive Summary, Key Technical Concepts, Topic Timeline, Next-Class Action Items) for lecturer review before publishing.
6. **Part 6 — Batch Homework Review (`0–100`) & Anonymized Peer Insights:**
   - Dual submission via **public GitHub repository URL** or code/file upload; lecturer triggers **batch cohort evaluation** via **Google Gemini (`gemini-3.5-flash-lite`)**, issuing each student a **`0–100` numeric score**, focused qualitative feedback paragraph, and anonymized class comparison (no peer code/identity leakage) alongside a full unmasked lecturer cohort matrix.

---

## Technology Stack

- **Runtime & Deployment:** Docker & Docker Compose (`python:3.12-slim` + `postgres:16`); target cloud deployment on **GCP Cloud Run** + **GCP Cloud SQL (PostgreSQL 16)** (`DATABASE_URL`). Zero local `.venv` or SQLite.
- **Backend & Web UI:** Python 3.12, **Django 5.2 LTS**, `psycopg 3`, Gunicorn 27, WhiteNoise 6, HTML5 + Bootstrap 5 + 2-second JSON polling.
- **Vision & Document Engine:** `opencv-python-headless` + `onnxruntime` (`YOLOv8n`/`YOLO11n` ONNX), `qrcode`, `openpyxl`.
- **AI & Repo Inspection:** Google Gemini API (`google-genai` / `gemini-3.5-flash-lite` — exclusive AI backend) + read-only GitHub REST API / shallow fetch.

---

## Documentation Index

| Document | Description | Assignment Item |
| :--- | :--- | :--- |
| [Technical Tools Report](./docs/tools.md) | Stack rationale, container-only policy & verified Docker spikes (Core, OpenCV/ONNX, GitHub, Gemini SDK) | To-Do #3 |
| [Statement of Work (SoW)](./docs/sow.md) | Finalized scope (Parts 1–6), exclusions, 12-item schedule & risk register | To-Do #4 |
| [Software Requirements Specification (SRS)](./docs/srs.md) | Integrated Use Cases (`UC-01`..`07`), `REQ-*` catalog, Gherkin scenarios & NFRs | To-Do #5 & #6 |
| [Software Design Document (SDD)](./docs/sdd.md) | C4 Levels 1–3, modular OOP services, container topology & ADRs | To-Do #7 |
| [Engineering Design Document (EDD)](./docs/edd.md) | UML Class Diagram, core algorithms, sequence/state diagrams & `/api/v1/` API | To-Do #8 |
| [Test Plan & Descriptions (STP / STD)](./docs/stp-std.md) | Docker PostgreSQL test strategy, class-mapped tests & 100% RTM | To-Do #9 |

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
- [x] **10.** Implement & test the containerized Django + PostgreSQL 16 web app (`smartclass/`, `classroom/`, `Dockerfile`, `docker-compose.yml` — 23/23 `pytest` tests passing in Docker)
- [ ] **11.** Perform 10-minute live demo in class (~25/11/2026)
- [ ] **12.** Finalize conclusion & results write-up
