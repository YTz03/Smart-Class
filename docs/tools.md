# Smart Class — Technical Tools & Feasibility Report

**Project:** Smart Class — Web-Based Classroom Engagement & AI Assessment Tool
**Course:** Introduction to Software Engineering (OOP/OOD), Ariel University (Lecturer: Prof. Boaz Ben-Moshe)
**Document Role:** Assignment Ex2 To-Do #3 (*Technical-related tools report — tested in real life*)

---

## 1. Execution & Environment Policy

All backend dependencies, database engines, computer-vision libraries, and tests run strictly inside **Docker containers** (`python:3.12-slim` + `postgres:16` via Docker Compose) for development, benchmarking, and grading portability. Local host virtual environments (`.venv`) and SQLite databases are **explicitly excluded**.

- **Local / Grading Environment:** Docker Compose (`web` service on `python:3.12-slim`, `db` service on `postgres:16`).
- **Target Cloud Production:** **GCP Cloud Run** (stateless Django container) + **GCP Cloud SQL for PostgreSQL 16 (Private IP)**; credentials injected as `DB_HOST`/`DB_PORT`/`DB_NAME`/`DB_USER`/`DB_PASSWORD` (Secret Manager). `DATABASE_URL` is used for local Compose.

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

### 2.2 CV, AI & GitHub Inspection Tools (Verified SDK & Container Spikes)
| Layer | Tool / Library | Measured Container Version | Target Role & Verification Status |
| :--- | :--- | :--- | :--- |
| **Lecture-Hall Headcount (CV)** | **`opencv-python-headless` + `onnxruntime` + `numpy` (`YOLOv8n` ONNX)** | `opencv-python-headless 5.0.0`, `onnxruntime 1.32.0`, `numpy 2.5.4` | Local CPU `person` class detection on a single uploaded classroom photo. Avoids heavyweight PyTorch (~2 GB image bloat) and keeps student faces off external cloud APIs. **Uploaded photo bytes are decoded in RAM and discarded immediately after counting; only the integer count persists.** *(Status: **Verified** in `python:3.12-slim` against real assignment lecture-hall photo.)* |
| **AI Media & Grading Engine** | **Google Gemini API (`google-genai`, `pydantic`, `gemini-3.5-flash-lite`)** | `google-genai 3.3.0`, `pydantic 2.14.3` | **Exclusive AI provider — zero local/deterministic mock fallback.** Migrated from deprecated `gemini-2.5-flash` (which faces Google deprecation/rerouting) to **`gemini-3.5-flash-lite`** (default, set by `GEMINI_MODEL`); on 503/429 the service retries once and then falls back (at once on 404) to `gemini-3.5-flash` and `gemini-3.1-flash-lite`. Part 5 processes `.vtt`/`.srt`/`.txt` transcripts, raw text, or `.mp4`/`.m4a`/`.mp3` audio/video uploads into structured 4-section student draft summaries plus a private lecturer teaching-quality review. Part 6 runs batch comparative evaluation outputting a `0–100` numeric score, qualitative feedback, and anonymized peer context. *(Status: **SDK & Structured JSON Schemas Verified** in container; **both Part 5 lecture summary + private teaching-quality review (`.vtt` transcript + `.m4a` audio, 2026-11-30) and Part 6 batch homework review (2026-11-25) verified live** against the real Gemini API — see §3.2.)* |
| **GitHub Repo Inspection** | **GitHub REST API (`httpx`)** | `httpx 0.28.1` | Reads student-submitted public GitHub repository URLs safely (`default_branch` resolution, extension allowlists, vendor skipping, `150 KB` byte cap, RFC 9457 `404` mapping). *(Status: **Verified** in `python:3.12-slim`.)* |

### 2.3 AI Tutor Tools and Locked Versions
| Layer | Tool / Library | Locked Version | Purpose & Notes |
| :--- | :--- | :--- | :--- |
| **PDF Text** | **`pypdfium2`** | `5.16.1` | Reads lesson and homework PDFs page by page. In a test with a Hebrew PDF, `pypdf` returned the words of each Hebrew line in reverse order and `pypdfium2` returned them correctly. It has a permissive licence and adds about 9 MB. PDFium is not thread-safe, so `DocumentTextExtractor` holds one process-wide lock around every call. |
| **PowerPoint Text** | **`python-pptx`** | `1.0.2` | Reads slide text, tables, grouped shapes and speaker notes, keeping the slide numbers used in references. |
| **Dependency Locking** | **`uv` (`uv pip compile`)** | run when regenerating | `requirements.in` lists the direct dependencies. `requirements.txt` is compiled from it (the command is at the top of `requirements.in`) and pins every version, so builds are repeatable. |

**Known limit:** a PDF line that mixes Hebrew and English came out with its parts reordered in both PDF readers, although the words were intact. PowerPoint files are an option when results are poor. Scanned pages have no text and are reported to the lecturer.

The versions in the tables above are those measured in the earlier spikes. The locked versions now include `Django 5.2.19`, `gunicorn 27.0.1`, `psycopg 3.3.9`, `google-genai 3.6.1`, `pydantic 2.14.4`, `numpy 2.5.5` and `opencv-python-headless 5.1.0.95`.

### 2.4 Gemini Notes for the AI Tutor
- **Structured output:** tutor answers, question drafts and confusion summaries request JSON with a Pydantic response schema, and the reply is validated and checked in code before it is saved or shown.
- **Model fallback:** `GEMINI_MODEL` first, then `gemini-3.5-flash` and `gemini-3.1-flash-lite`. A busy model (503/429) is retried once. A missing model (404) or a timeout moves to the next model. Every call has a time limit (see SDD ADR-11).
- **Cost (checked 2026-12-30):** at $0.30 per million input tokens and $2.50 per million output tokens, a question on a full-size lesson of about 50,000 tokens costs roughly $0.02 before any caching discount. The default model accepts 1,048,576 input tokens.
- **Recommendation for real students:** use a paid Gemini project. Google's terms say human reviewers may read what is sent through unpaid services, and ask not to send personal information there. Free per-minute request limits may also be too low for a class. Limits apply to the whole project, so check the real values in the account. Google still logs paid requests for a limited time.

### 2.5 Cloud Run Notes
The application has **not been tested on Cloud Run yet** with these settings.
- Set `SECRET_KEY` (for example from Secret Manager). With `DEBUG` off the container does not start without it.
- Use instance-based billing. The confusion summary runs in a thread after the response, and needs CPU then. Otherwise it may be slow or fail, and is shown as failed after 5 minutes.
- The image runs Gunicorn with 2 processes of 40 threads, which can open up to 80 database connections for request threads in one instance. Check this against the Cloud SQL connection limit and the number of instances.

---

## 3. Real-Life Docker Container Verification Spikes

### 3.1 Executed Benchmark Results (Verified)
The following real-life benchmarks were executed inside isolated `python:3.12-slim` and `postgres:16.15` Docker containers:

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

3. **Phase A Container Spike (`python:3.12-slim` — CV Photo Headcount, GitHub Repo Reader & Gemini SDK):**
   - Installed environment: `opencv-python-headless 5.0.0`, `onnxruntime 1.32.0`, `numpy 2.5.4`, `httpx 0.28.1`, `google-genai 3.3.0`, `pydantic 2.14.3`.
   - **Spike 5 (Photo Headcount on Ex2 Assignment Lecture-Hall Photo — `2000x1500`, `322582` bytes):**
     - `Model URL: https://huggingface.co/Kalray/yolov8/resolve/main/yolov8n.onnx` | `Model size: 12.24 MB` | `I/O shapes: input=[1, 3, 640, 640], output=[1, 84, 8400]`
     - **`Cold load time: 21.25 ms`** | **`Warm CPU infer: 50.39 ms avg over 5 runs`** (`[62.33, 51.79, 44.04, 44.33, 49.48]`)
     - **`Person count (conf=0.25, nms=0.45): 15`** | **`Person count (conf=0.15, nms=0.45): 20`** *(captures partially occluded students seated behind desks/laptops)* | `Temp files created: []`
     - Verdict: Sub-`100 ms` total CPU execution with zero temporary files cleanly satisfies `< 5 s` UX and strict image-purge privacy.
   - **Spike 6 (GitHub Public Repo Reader — `httpx` + GitHub REST API):**
     - Dynamic `default_branch` inspection on public repository **`pallets/markupsafe` (`branch=main`)**: **`27` allowed blobs discovered and fetched (`50900 bytes` within `150 KB` cap) in `8574.53 ms`** via sequential per-file raw fetches; missing/private repository checks (`YTz03/Smart-Class` probe + `nonexistent-repo-404-test`) mapped `HTTP 404` cleanly to RFC 9457 `GITHUB_REPO_NOT_FOUND`.
     - Architectural Takeaway: Switching production `GitHubRepoService` from per-file raw requests to a single `GET /repos/{owner}/{repo}/zipball/{default_branch}` download eliminates `N`-file HTTP latency and preserves unauthenticated GitHub rate limits.
   - **Spike 7 (Google Gemini SDK `google-genai` & Pydantic Constraints):**
     - Verified `SessionSummaryDraftSchema` keys (`['executive_summary', 'key_concepts', 'topic_timeline', 'action_items']`), `StudentSubmissionReviewSchema.score` integer constraints (`minimum: 0`, `maximum: 100`), `genai.Client` JSON config serialization, and fail-fast RFC 9457 `503 GEMINI_UNAVAILABLE` output *(live API round-trip skipped because `GEMINI_API_KEY` was unset in the ephemeral container env)*.

### 3.2 Live Gemini Verification (2026-11-25 & 2026-11-30)
**Executed — Part 6 batch homework review (live, real `GEMINI_API_KEY`, default model `gemini-3.5-flash-lite`):** the opt-in test `test_live_gemini_batch_review_shared_vs_individual_mistakes` (`docker compose exec -T -e RUN_LIVE_GEMINI=1 web pytest classroom/tests.py -k live_gemini -s`) submitted an assignment with no explicit rubric (Q1 `add`, Q2 `reverse`, Q3 `is_palindrome`) and 3 students: two made the identical mistake on Q2, one made a different mistake on Q3.
- Result: **passed** (whole test ≈ 5 s including DB setup). Each student received an integer `0–100` score (all `67`, batch average `66.7`), a per-question feedback paragraph, and an anonymized peer note with no names/IDs.
- Rubric derivation: the cohort summary shows the AI derived an equal-weight rubric (Q1/Q2/Q3 ≈ 33.3 points each) on its own.
- Shared vs. individual mistakes: the two students with the same Q2 mistake were told *"more students in the class made the exact same mistake on Q2"*; the student whose Q3 mistake was unique was told it was *"an individual gap"* and that classmates solved it correctly.
- Observation: the AI's wording is slightly awkward ("more students in the class" when exactly two shared the mistake) but factually correct. The lecturer-only `cohort_summary` contains real student names; it is not exposed on the student `my-review` endpoint.

**Executed — Part 5 lecture summary + private teaching-quality review (live, real `GEMINI_API_KEY`, default model `gemini-3.5-flash-lite`, re-verified 2026-11-30):**
- **`.vtt` transcript (`test_live_gemini_summary_from_vtt_transcript`):** **passed** (`latency = 3.24 s`). Produced a 3-paragraph `executive_summary`, 4 `key_concepts`, 5 timestamped `topic_timeline` entries (`00:00`–`01:25`), 3 `action_items`, **and** a grounded `teaching_review` (`overall_assessment`, 3 `what_went_well` points praising the 10M-row scenario and phonebook analogy, 3 `areas_for_improvement` catching the rushed ending and deferred `EXPLAIN` docs, and 3 `actionable_recommendations`), saved `DRAFT` + private `teaching_review`, left 0 temp files, and published only the 4 student sections to `PUBLISHED`.
- **`.m4a` audio upload (`test_live_gemini_summary_from_audio_upload`):** **passed** (`latency = 7.16 s`, including Gemini File API upload, audio transcription/analysis, and remote file deletion; 225 KB AAC `.m4a` lecture audio). Produced a 3-paragraph `executive_summary`, 4 `key_concepts`, 4 timestamped `topic_timeline` segments (`00:00`–`00:45`), 3 `action_items`, **and** a grounded `teaching_review` (`overall_assessment`, 3 `what_went_well` points, 2 `areas_for_improvement` noting lack of visual `EXPLAIN` demos and lack of checks for understanding, and 2 `actionable_recommendations`), left 0 leftover `smartclass_media_*` temp files on disk, and published only the 4 student sections to `PUBLISHED`.
- Note: the tests do not log which model in the fallback chain (`gemini-3.5-flash-lite` -> `gemini-3.5-flash` -> `gemini-3.1-flash-lite`) answered each call.

---

## 4. Explicitly Rejected Tools & Anti-Goals
| Tool / Approach | Reason for Rejection |
| :--- | :--- |
| **SQLite in Production / Compose** | Fails concurrent classroom bursts (`database is locked`) and differs semantically from Cloud SQL PostgreSQL. |
| **Local PyTorch + Ultralytics Runtime** | Adds ~2+ GB of heavy ML dependencies inside the container; ONNX Runtime + OpenCV achieves identical YOLO inference with ~10x smaller image footprint. |
| **Deterministic / Mock AI Fallback** | Explicitly excluded in final specification; Gemini API (default `gemini-3.5-flash-lite`, with fallback models) is the single authoritative AI engine for Parts 5 & 6. |
| **Moodle / Zoom / "מידע אישי" Integrations** | Explicitly forbidden by Ex2 specification; Smart Class operates standalone with manual/file inputs. |
| **GPS / Geolocation Check-In** | Unreliable indoors across lecture-hall floors/concrete walls; replaced with projector 15s HMAC QR + 4-digit PIN + signed device cookie + photo headcount audit. |
| **SPA Build Pipelines (React/Vite/Next.js)** | Unnecessary dual-build complexity for a 10-day OOP/OOD KISS web deliverable. |
