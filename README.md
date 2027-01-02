# Smart Class — Web-Based Teaching & AI Assessment Tool

**Course:** Introduction to Software Engineering (OOP/OOD), Ariel University  
**Lecturer:** Prof. Boaz Ben-Moshe  
**Assignment:** Ex2 — *Vibe Coding & Deep Designing: Web-Based Teaching Tool*  
**Submission Deadline:** 25/11/2026  

---

## Problem & Scope

**Smart Class** is a standalone, container-native Django web application that reduces classroom operational friction for university lecturers and students—without requiring Moodle, Zoom APIs, "מידע אישי", or native mobile apps.

### Core Functional Scope (Finalized Parts 1–6 + Student Hub)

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
7. **Student Hub (`/student/`):** two-level passwordless navigation — enter Student ID once, see your courses, then each course's lessons (live/past, published summaries) and homework (`/student/courses/<id>/`).

---

## Technology Stack

- **Runtime & Deployment:** Docker & Docker Compose (`python:3.12-slim` + `postgres:16`); cloud deployment on **GCP Cloud Run** + **GCP Cloud SQL (PostgreSQL 16, Private IP)** (`DB_HOST`/`DB_PORT`/`DB_NAME`/`DB_USER`/`DB_PASSWORD` via Secret Manager; `DATABASE_URL` is used for local Compose). Zero local `.venv` or SQLite. Lecturer accounts are created by an administrator (public self-registration is disabled); Django admin lives at `/management-dashboard/`.
- **Backend & Web UI:** Python 3.12, **Django 5.2 LTS**, `psycopg 3`, Gunicorn 27, WhiteNoise 6, HTML5 + Bootstrap 5 + 2-second JSON polling.
- **Vision & Document Engine:** `opencv-python-headless` + `onnxruntime` (`YOLOv8n`/`YOLO11n` ONNX), `qrcode`, `openpyxl`.
- **AI & Repo Inspection:** Google Gemini API (`google-genai` / default `gemini-3.5-flash-lite` with fallback to `gemini-3.5-flash` / `gemini-3.1-flash-lite` — exclusive AI backend) + read-only GitHub REST API / shallow fetch.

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
- [x] **10.** Implement & test the containerized Django + PostgreSQL 16 web app (`smartclass/`, `classroom/`, `Dockerfile`, `docker-compose.yml` — 36 `pytest` tests passing + 3 opt-in live-Gemini tests (all verified live) in Docker)
- [ ] **11.** Perform 10-minute live demo in class (~25/11/2026)
- [ ] **12.** Finalize conclusion & results write-up

---

## How to Activate Smart-Class

### 1. Configure Environment Variables (Required for AI Features)
To use **Lesson Summary** (Part 5) and **Homework Checker** (Part 6), you need a Google Gemini API key. Copy `.env.example` to `.env` in the project root and set your key:

```bash
# Windows (PowerShell)
Copy-Item .env.example .env

# Linux / macOS
cp .env.example .env
```

Then edit `.env` and add your key (never commit `.env` to Git):

```env
GEMINI_API_KEY=your_api_key_here
# Optional: override the default model (gemini-3.5-flash-lite)
# GEMINI_MODEL=gemini-3.5-flash-lite
```

**How to get a Gemini API key:**
1. Go to [Google AI Studio](https://aistudio.google.com/app/apikey) and sign in with your Google account.
2. Click **Create API key** (choose a new or existing Google Cloud project if prompted).
3. Copy the generated key and paste it into your `.env` file as `GEMINI_API_KEY=...`.

> **Note:** Without `GEMINI_API_KEY`, the app still runs normally (attendance, photo headcount, Q&A, polls, exports), and AI endpoints intentionally return an error rather than fake/mock output: `"GEMINI_API_KEY is not configured; synthetic AI fallback is disabled."`
> If you add or change `.env` while the containers are already running, apply it with `docker compose up -d web`.

### 2. Start the Web Application (Docker Compose)
> **Prerequisite:** Make sure **Docker** (Docker Desktop on Windows, or the Docker daemon on Linux) is running first.

```bash
docker compose up --build
```
The server will be available at `http://127.0.0.1:8000` (lecturer dashboard at `/lecturer/`).

**Default Demo Lecturer Login** *(seeded via `seed_demo`)*:

- **Username:** `lecturer`
- **Password:** `smartclass2026`
- **Demo Session Code:** `DEMO26`

### 3. Launch the Lecturer HUD
> **One-Time Setup (Windows & Linux):** Install PySide6 and register the `smartclass-hud://` desktop protocol so the browser button launches the native always-on-top overlay directly:
> ```bash
> pip install -r hud/requirements-hud.txt
> python hud/register_protocol.py
> ```

- **From the Session Page (1-Click):** Open any active session in `/lecturer/` and click the **Launch HUD** button (right next to *Open Projector View*). Chrome will launch the native frameless, always-on-top HUD overlay.
- **Or from the Terminal:**
  ```bash
  python hud/launcher.py --url http://127.0.0.1:8000 --session <SESSION_CODE>
  ```
- **Controls:**
  - **Drag** the minimized `SC` button anywhere on screen.
  - **Click `SC`** to open QR Code, Q&A (Resolve / Pin as Example / Clickable Comments), and Polls (Active, Prepared Polls folder, and Quick Presets).
  - **Click `?`** whenever a new student question arrives to open and handle it in 1 click.

### 4. Shut Down & Clean Up Docker Memory
1. **Close the Lecturer HUD:** Click the `×` button in the top-right corner of the expanded HUD panel.
2. **Stop the Smart-Class Containers:**
   ```bash
   # Stop and remove containers (keeps your PostgreSQL database data)
   docker compose down
   ```
   *(To also delete the local PostgreSQL database volume, run `docker compose down -v`.)*
3. **Free Disk Space & Docker Cache:**
   ```bash
   # Remove unused images, stopped containers, and build cache
   docker system prune -af
   docker builder prune -af
   ```
4. **Free RAM:** Quit **Docker Desktop** from the Windows system tray (or stop the Docker service on Linux with `sudo systemctl stop docker`).
