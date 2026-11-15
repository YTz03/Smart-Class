# Smart Class — Technical Tools & Feasibility Report

**Project:** Smart Class — Web-Based Classroom Engagement & AI Assessment Tool
**Course:** Introduction to Software Engineering (OOP/OOD), Ariel University (Lecturer: Prof. Boaz Ben-Moshe)
**Document Role:** Assignment Ex2 To-Do #3 (*Technical-related tools report — tested in real life*)

---

## 1. Execution & Environment Policy

All backend dependencies, database engines, computer-vision libraries, and tests run strictly inside **Docker containers** (`python:3.12-slim` + `postgres:16` via Docker Compose) for development, benchmarking, and grading portability. Local host virtual environments (`.venv`) and SQLite databases are **explicitly excluded**.

- **Local / Grading Environment:** Docker Compose (`web` service on `python:3.12-slim`, `db` service on `postgres:16`).
- **Target Cloud Production:** **GCP Cloud Run** (stateless Django container) + **GCP Cloud SQL for PostgreSQL 16** connected via `DATABASE_URL`.

---

## 2. Selected Technology Stack

### 2.1 Core Web, Auth, & Database Stack (Verified in Container Spikes)
| Layer | Tool / Library | Measured Container Version | Purpose & Engineering Rationale |
| :--- | :--- | :--- | :--- |
| **Web Framework** | **Django LTS** | `Django 5.2.19` | Full-stack MVC (`MVT`) framework supporting multi-teacher authentication (`django.contrib.auth`), ORM `F()` atomic counters, `UniqueConstraint` race guards, CSRF protection, signed cookies, and server-side templates. |
| **Database Engine** | **PostgreSQL** | `postgres:16.15` (`psycopg 3.3.8`) | Production-grade ACID relational storage supporting concurrent classroom bursts (100+ simultaneous check-ins/votes/comments) without SQLite write locks. |
| **WSGI & Static Files** | **Gunicorn + WhiteNoise** | `gunicorn 27.0.0`, `whitenoise 6.12.0` | Multi-worker container WSGI server and compressed static asset delivery without requiring a separate Nginx sidecar on Cloud Run. |
| **Frontend UI** | **HTML5 + Bootstrap 5 + Vanilla JS (`fetch`)** | CDN / bundled static | Responsive mobile-first student view & high-contrast projector UI; supports UTF-8 Hebrew/English bilingual content and 2-second JSON polling without npm/SPA build overhead (KISS). |
| **QR Generation** | **`qrcode` (Python)** | `qrcode 8.2` | Server-side SVG QR rendering (`<svg>`) rotated every 15 seconds with zero temporary image files on disk. |
| **Spreadsheet I/O** | **Python `csv` + `openpyxl`** | stdlib + `openpyxl 3.1.5` | Ingests `.csv` / `.xlsx` teacher course rosters (`Student ID`, `Full Name`) and generates UTF-8-BOM CSVs and formatted `.xlsx` sheets (per-lecture and full-course matrix). |

### 2.2 Newly Selected Tools for CV, AI & GitHub Inspection (Pending Pre-Implementation Container Spikes)
| Layer | Tool / Library | Target Role | Privacy / Failure / Design Notes |
| :--- | :--- | :--- | :--- |
| **Lecture-Hall Headcount (CV)** | **`opencv-python-headless` + `onnxruntime` (`YOLOv8n` / `YOLO11n` ONNX)** | Part 1 Photo Headcount | Local CPU `person` class detection on a single uploaded classroom photo. Avoids heavyweight PyTorch (~2 GB image bloat) and keeps student faces off external cloud APIs. **Uploaded photo bytes are processed in memory and discarded immediately after counting; only the integer count is saved.** *(Status: Pending Container Spike Verification against sample classroom photo.)* |
| **AI Media & Grading Engine** | **Google Gemini API (`google-genai`, `gemini-2.5-flash`)** | Part 5 Lecture Summary & Part 6 Homework Peer Review | **Exclusive AI provider — zero local/deterministic mock fallback.** Part 5 processes `.vtt`/`.srt`/`.txt` transcripts, raw text, or `.mp4`/`.m4a`/`.mp3` audio/video uploads into structured 4-section draft summaries. Part 6 runs batch comparative evaluation across all submissions, outputting a `0–100` numeric score, focused qualitative feedback, and anonymized peer context. Requires `GEMINI_API_KEY`; transient errors surface retryable Problem Details rather than fake summaries. *(Status: Pending Container Spike Verification.)* |
| **GitHub Repo Inspection** | **GitHub REST API / Shallow Fetch (`httpx` + zipball/blob or `git clone --depth 1`)** | Part 6 GitHub Submission Input | Reads student-submitted public GitHub repository URLs safely (file-count/size/extension allowlists, binary skipping, request timeout caps) before batch analysis. *(Status: Pending Container Spike Verification.)* |

---

## 3. Real-Life Docker Container Verification Spikes

### 3.1 Executed Benchmark Results (Verified)
The following real-life benchmarks were executed inside isolated `python:3.12-slim` and `postgres:16.15` Docker containers connected over a Docker bridge network:

1. **In-Container Core Application Spike (`python:3.12-slim`):**
   - Installed environment: `Django 5.2.19`, `psycopg 3.3.8`, `qrcode 8.2`, `openpyxl 3.1.5`, `gunicorn 27.0.0`, `whitenoise 6.12.0`.
   - **`[1] HMAC 15s Token + 4-Digit PIN (10000 ops): 13.07 ms (1.31 us/op)`**
     - Sample Token: `fd7882dc3180` | Sample 4-Digit PIN: `6195`
     - Verdict: Negligible CPU overhead for rolling 15-second classroom tokens (`+1` bucket / `30s` total grace window).
   - **`[2] qrcode SVG generation (100 QRs): 339.63 ms (3.40 ms/QR)`**
     - Sample SVG size: `9018 bytes` | Valid SVG: `True`
     - Verdict: At 3.40 ms per SVG, regenerating QRs every 15 seconds on projector polling imposes sub-millisecond amortized load.
   - **`[3] CSV Export (200 students, UTF-8-BOM): 14549 bytes in 0.20 ms`**
     - Verdict: UTF-8 BOM (`\ufeff`) preserves Hebrew and Latin student names cleanly in Microsoft Excel and Google Sheets.
   - **`[4] openpyxl .xlsx Export (200 students, bilingual): 9776 bytes in 6.78 ms`**
     - Verdict: Native workbook generation (headers, status tags, and summary blocks) completes well under synchronous HTTP request budgets.

2. **PostgreSQL 16 Concurrency & Duplicate-Check-In Spike (`postgres:16.15`, 16-thread `ThreadPoolExecutor`):**
   - Workload: 70 parallel check-in `INSERT` transactions (`50 unique students + 20 simultaneous duplicate race attempts` constrained by `(session_id, student_id)`).
   - Result: **`70 parallel requests (50 unique + 20 duplicate races): 113.39 ms`**
   - Integrity Outcome: **`Results -> 201 Created: 50 | 409 Conflict: 20 | Total DB rows: 50`**
   - Verdict: PostgreSQL `UNIQUE` constraints and atomic transaction handling eliminate double-marking and double-voting under realistic lecture-hall burst loads.

### 3.2 Scheduled Container Spikes (Before Feature Implementation — To-Do #10)
The three tools added during our finalized feature specification have clear acceptance criteria and will be benchmarked inside `python:3.12-slim` before wiring into production views:
1. **CV Photo Headcount Spike (`opencv-python-headless` + `onnxruntime` + `YOLOv8n`/`YOLO11n` ONNX):** Measure cold-start model load time, Docker image size delta, CPU inference latency (`target < 5s`), and person-count accuracy on the assignment's lecture-hall reference photo (non-trivial seated classroom behind desks/laptops).
2. **Gemini API (`gemini-2.5-flash`) Structured Output & Media Spike:** Verify JSON schema adherence, `.mp4`/`.m4a`/`.vtt` summarization turnaround, and multi-submission batch homework prompt sizing with `0–100` scoring.
3. **GitHub Public Repo Reader Spike:** Verify safe repository tree fetch, size truncation (`target <= 150 KB` source context per repo), and private/404/rate-limit error handling.

---

## 4. Explicitly Rejected Tools & Anti-Goals
| Tool / Approach | Reason for Rejection |
| :--- | :--- |
| **SQLite in Production / Compose** | Fails concurrent classroom bursts (`database is locked`) and differs semantically from Cloud SQL PostgreSQL. |
| **Local PyTorch + Ultralytics Runtime** | Adds ~2+ GB of heavy ML dependencies inside the container; ONNX Runtime + OpenCV achieves identical YOLO inference with ~10x smaller image footprint. |
| **Deterministic / Mock AI Fallback** | Explicitly excluded in final specification; Gemini API (`gemini-2.5-flash`) is the single authoritative AI engine for Parts 5 & 6. |
| **Moodle / Zoom / "מידע אישי" Integrations** | Explicitly forbidden by Ex2 specification; Smart Class operates standalone with manual/file inputs. |
| **GPS / Geolocation Check-In** | Unreliable indoors across lecture-hall floors/concrete walls; replaced with projector 15s HMAC QR + 4-digit PIN + signed device cookie + photo headcount audit. |
| **SPA Build Pipelines (React/Vite/Next.js)** | Unnecessary dual-build complexity for a 10-day OOP/OOD KISS web deliverable. |
