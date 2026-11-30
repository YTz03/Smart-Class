# Smart Class — Software Design Document (SDD)

**Project:** Smart Class — Web-Based Classroom Engagement & AI Assessment Tool
**Course:** Introduction to Software Engineering (OOP/OOD), Ariel University
**Architecture Style:** Modular Layered MVT + Domain Service Layer (C4 Model)
**Document Role:** Assignment Ex2 To-Do #7 (*Main Software Components & Architecture*)

---

## 1. System Context (C4 Level 1)

Smart Class operates as a self-contained classroom engagement and AI review hub. Lecturers authenticate via standard Django accounts; students interact seamlessly using only their `Student ID` and `Full Name`. External connectivity is restricted strictly to **Google Gemini API** (AI media summary & homework evaluation) and read-only **GitHub Public Repositories** (homework code inspection), with zero LMS/Zoom/"מידע אישי" integrations.

```mermaid
flowchart LR
    Lecturer["👩‍🏫 Lecturer<br/>(Django Auth Login)"]
    Student["👨‍🎓 Student<br/>(ID + Full Name, Zero Password)"]

    SmartClass["🎓 Smart Class Platform<br/>(Django 5.2 LTS + Local CV ONNX)"]

    Gemini["✨ Google Gemini API<br/>(gemini-3.5-flash-lite + fallbacks)"]
    GitHub["🐙 GitHub Public Repos<br/>(REST API / Shallow Fetch)"]

    Lecturer -->|"Manages Courses & Rosters,<br/>Runs QR/PIN & Photo Audit,<br/>Exports Sheets, Moderates Q&A/Polls,<br/>Publishes Summaries, Runs Batch Grading"| SmartClass
    Student -->|"Scans QR / Enters PIN,<br/>Posts Q&A & Replies,<br/>Votes in Survey Polls,<br/>Submits GitHub/File Homework"| SmartClass
    SmartClass -->|"Transcripts / Audio-Video & Batch Submissions<br/>(4-Part Summary, Teaching Review & 0-100 Grading)"| Gemini
    SmartClass -->|"Reads Public Repo Source Tree"| GitHub
```

---

## 2. Container Architecture (C4 Level 2 — Docker Compose & GCP Cloud Run)

Smart Class uses identical containerized runtime semantics locally (`docker compose`) and in cloud production (**GCP Cloud Run** + **GCP Cloud SQL via Private IP**; DB credentials supplied as `DB_HOST`/`DB_PORT`/`DB_NAME`/`DB_USER`/`DB_PASSWORD` from Secret Manager, `DATABASE_URL` locally). Django admin is served at `/management-dashboard/`.

```mermaid
flowchart TB
    subgraph ClientDevices["Client Devices"]
        LBrowser["💻 Lecturer Desktop Browser<br/>(Control Dashboard + Projector View)"]
        SBrowser["📱 Student Mobile Browser<br/>(QR Check-In + Q&A/Polls + Homework Portal)"]
    end

    subgraph Runtime["Docker / GCP Cloud Run Container (python:3.12-slim)"]
        Gunicorn["⚙️ Gunicorn 27.0 WSGI Server"]
        WhiteNoise["📦 WhiteNoise 6.12 Static Assets (Bootstrap 5)"]
        DjangoApp["🐍 Django 5.2 LTS App + Modular OOP Services"]
        CVEngine["👁️ Local CPU CV Inference<br/>(OpenCV + ONNX Runtime YOLOv8n/YOLO11n)<br/>In-Memory Only — Photos Immediately Purged"]
    end

    DB[("🗄️ PostgreSQL 16 Database<br/>(postgres:16 in Compose / GCP Cloud SQL)<br/>ACID + UniqueConstraints + F() Counters")]

    ExtGemini["✨ Google Gemini API (HTTPS)"]
    ExtGitHub["🐙 GitHub REST / Public Git (HTTPS)"]

    LBrowser <-->|"HTTPS (HTML Templates + 2s JSON Polling)"| Gunicorn
    SBrowser <-->|"HTTPS (QR URL / PIN + REST JSON)"| Gunicorn
    Gunicorn --> WhiteNoise --> DjangoApp
    DjangoApp <-->|"In-Process Numpy Array"| CVEngine
    DjangoApp <-->|"Parameterized SQL via psycopg 3"| DB
    DjangoApp <-->|"google-genai SDK (Bounded Timeouts)"| ExtGemini
    DjangoApp <-->|"Read-Only Source Fetch (Capped Bytes)"| ExtGitHub
```

---

## 3. Component Architecture (C4 Level 3 — Modular OOP Services)

Business logic lives exclusively inside `classroom/services/` rather than Django views or fat models, ensuring single responsibility and high unit-testability.

```mermaid
flowchart TB
    Views["Django Web Views & /api/v1/ REST Controllers"]

    Views --> RosterSvc["RosterService<br/>(CSV/XLSX Roster Parser & ID Matcher)"]
    Views --> TokenSvc["AttendanceTokenService<br/>(15s HMAC QR + 4-Digit PIN + SVG)"]
    Views --> RegSvc["AttendanceRegistrationService<br/>(Cookie Lock, Cutoff, Pending Queue, Overrides)"]
    Views --> PhotoSvc["PhotoHeadcountService<br/>(OpenCV + YOLO ONNX Count & Image Purge)"]
    Views --> ExportSvc["SpreadsheetExportService<br/>(Per-Lecture & Course Matrix CSV/XLSX)"]
    Views --> InterSvc["ClassroomInteractionService<br/>(Tagged Q&A + Replies + Sequential Polls)"]
    Views --> GitSvc["GitHubRepoService<br/>(Safe Public Repo Fetch & Filter)"]
    Views --> GeminiSvc["GeminiAIService<br/>(Gemini 3.5 Flash-Lite Summary, Teaching Review & Batch 0-100 Grading + fallback)"]
    Views --> ErrHandler["ProblemDetailsErrorHandler<br/>(RFC 9457 application/problem+json)"]

    RosterSvc & RegSvc & PhotoSvc & ExportSvc & InterSvc & GeminiSvc --> ORM["Django ORM & PostgreSQL 16"]
```

### 3.1 Core Service Responsibilities

| Component | Module / Owner | Core Responsibility |
| :--- | :--- | :--- |
| **`RosterService`** | `services/roster.py` | Parses uploaded `.csv`/`.xlsx` rosters (`Student ID`, `Full Name`), normalizes UTF-8/BOM text, upserts `CourseRosterEntry`, and resolves ID-based membership checks. |
| **`AttendanceTokenService`** | `services/attendance_token.py` | Computes deterministic `15s` epoch-bucketed HMAC-SHA256 tokens and 4-digit PINs, validates `[bucket, bucket - 1]` (`30s` grace window; QR tokens additionally accept `bucket - 2` — `45s` total — when `extra_qr_grace=True`, i.e. the student has no saved identity), and renders inline SVG QR codes via `qrcode`. |
| **`AttendanceRegistrationService`** | `services/attendance_reg.py` | Enforces signed `device_lock` cookie (1 student ID per device/session), auto-flags unknown IDs as `PENDING (Not on Roster)`, assigns `PRESENT`/`LATE` via cutoff, and processes lecturer Approve/Reject/manual toggles. |
| **`PhotoHeadcountService`** | `services/photo_headcount.py` | Decodes uploaded lecture-hall photo bytes in memory with `opencv-python-headless`, runs local CPU `onnxruntime` (`YOLOv8n`/`YOLO11n` ONNX `person` detector), persists integer `photo_headcount`, supports manual adjustment, and immediately drops image buffers. |
| **`SpreadsheetExportService`** | `services/exports.py` | Streams UTF-8-BOM CSV and formatted `.xlsx` (`openpyxl`) workbooks for both **Per-Lecture Sheets** and **Full-Course Attendance Matrices**, flagging Pending rows, omitting Rejected rows, and adding the Session Summary + QR-vs-Photo Gap block. |
| **`ClassroomInteractionService`** | `services/interactions.py` | Manages `Question`/`Suggestion` comments, peer-anonymity display projection (`author_display` per viewer plus `public_author_display` for the projector), 1-level `CommentReply` threads, lecturer resolution/pinning/moderation, atomic `F('upvotes') + 1`, `LIVE`->`OFFLINE` badge state, and sequential survey polls (presets + custom, blind pre-vote results, `UniqueConstraint(poll, student_id)`). |
| **`GitHubRepoService`** | `services/github_repo.py` | Validates public GitHub URLs, downloads source trees cleanly with vendor/binary filtering and per-submission byte caps, and translates HTTP `404`/`403` into structured RFC 9457 errors. |
| **`GeminiAIService`** | `services/gemini_ai.py` | Exclusive **Google Gemini API** client (default `gemini-3.5-flash-lite` via `GEMINI_MODEL`; one retry on 503/429 then fallback to `gemini-3.5-flash` → `gemini-3.1-flash-lite`). Runs Part 5 transcript/audio/video extraction into a 4-section student `DRAFT` summary plus a separate private lecturer `teaching_review` (overall assessment, strengths, areas to improve, recommendations; cleaning temporary media) and Part 6 cohort batch evaluation (auto-derived 100-point rubric for unrubricated assignments, class-wide shared-mistake detection) returning `0–100` integer scores, qualitative paragraphs, and anonymized peer context. |
| **`ProblemDetailsErrorHandler`** | `services/errors.py` | Formats all `/api/v1/*` validation, conflict, auth, CV, GitHub, and Gemini failures as RFC 9457 `application/problem+json`. |

---

## 4. Cross-Cutting Engineering Principles

1. **Zero-Retention Media & Photo Privacy:** Classroom headcount photos never hit disk or PostgreSQL; CV inference runs on in-memory NumPy buffers and immediately releases them. Part 5 uploaded video/audio payloads are removed right after Gemini ingestion.
2. **Stateless Token & Export Streaming:** Rolling QR SVGs, HMAC validation, CSVs (`io.StringIO`), and `.xlsx` workbooks (`io.BytesIO`) execute purely in RAM for effortless horizontal scaling on Cloud Run.
3. **2-Second Lightweight Live State Polling:** `/api/v1/sessions/<code>/live-state/` serves a compact JSON snapshot (`< 2 KB` excluding long bodies) consumed by projector and mobile templates via vanilla `fetch`.
4. **Concurrency Safety via ACID Constraints:** Check-ins and poll votes rely on PostgreSQL `UniqueConstraint`s paired with `django.db.models.F()` atomic increments—eliminating race conditions under 100+ simultaneous classroom submissions.
5. **Fail-Loud External AI Reliability (No Mock Fallback):** Every Gemini API call enforces explicit timeouts, size checks, and bounded retries; persistent outages or invalid API credentials surface retryable RFC 9457 `503`/`504` responses rather than generating synthetic placeholder reviews or summaries.
6. **Tenant Isolation & Role Boundaries:** Teachers authenticate via Django Auth and can access/export/grade only courses they own (`course.lecturer == request.user`). Students identify via `Student ID + Full Name` and receive strictly scoped views (never classmates' unmasked anonymous Q&A authors, classmates' homework source code/scores, or the lecturer's private `teaching_review`).

---

## 5. Architecture Decision Records (ADRs)

### ADR-01: Stateless Time-Bucketed HMAC-SHA256 for 15s Rotating QR & PIN
- **Context:** QR/PIN check-in must block remote screenshot sharing without hammering PostgreSQL every 15 seconds or failing students mid-camera-focus.
- **Decision:** Compute `token` and 4-digit `pin` deterministically from `(session.hmac_secret, int(epoch // 15))` and validate `[current_bucket, current_bucket - 1]` (`30s` total grace window), verified in-container at `1.31 us/op`. **Amendment:** because a first-time student (no saved Student ID/Full Name) must type their identity after scanning, `verify_token_or_pin(..., extra_qr_grace=True)` also accepts `current_bucket - 2` for the QR token only (`45s`); `api_checkin` enables it when the client sends `first_time_login`, no identity cookies exist, or the signed `smartclass_first_qr` cookie (set by `/attend/<code>/?t=` for 120s) matches the submitted token. The PIN window is unchanged.

### ADR-02: 2-Second Stateless JSON Polling over WebSockets
- **Context:** Live projector QR/poll updates and mobile Q&A feeds need real-time responsiveness without stateful Redis/Channels infrastructure overhead on Cloud Run.
- **Decision:** Standardize on vanilla JS `setInterval(..., 2000)` HTTP JSON polling on stateless WSGI workers.

### ADR-03: Embedded QR Token URL + Corner 4-Digit PIN + Device-Lock Cookie (No GPS)
- **Context:** Indoor classroom GPS fails across multi-floor buildings, while back-row students sometimes struggle to scan small QR codes from afar.
- **Decision:** Embed `/attend/<code>/?t=<token>` inside the SVG QR, pair it with a compact corner 4-digit PIN from the same 15s bucket, and bind each browser to one `Student ID` per session using a signed HTTP-only cookie (`DEVICE_LOCKED` on second ID).

### ADR-04: Local CPU OpenCV + YOLOv8n/YOLO11n ONNX Runtime with Immediate Photo Purge
- **Context:** Feature #1 requires effortless classroom headcount verification (e.g., lecturer shooting a podium photo), while privacy and container footprint matter on Cloud Run.
- **Alternatives Rejected:** PyTorch + Ultralytics (~2+ GB image bloat); external Vision LLMs (latency + sending student faces off-site).
- **Decision:** Use `opencv-python-headless` + `onnxruntime` running quantized/lightweight `YOLOv8n` or `YOLO11n` ONNX on CPU in memory, expose manual lecturer correction, and discard raw image bytes immediately after counting.

### ADR-05: Exclusive Google Gemini API (default `gemini-3.5-flash-lite`, with model fallback) with Draft/Publish & Batch `0–100` Grading
- **Context:** Earlier drafts considered a deterministic local fallback for AI features, which risked masking real API configuration errors and producing shallow pseudo-summaries; additionally, `gemini-2.5-flash` is deprecated/rerouted by Google in favor of Gemini 3.x endpoints.
- **Decision:** Use **Google Gemini API exclusively** (default `gemini-3.5-flash-lite`, overridable with `GEMINI_MODEL`; on 503/429/404 retry once, then fall back to `gemini-3.5-flash` and `gemini-3.1-flash-lite` — still no mock/synthetic output) for Part 5 (`.vtt`/`.srt`/`.txt`/paste/`.mp4`/`.m4a`/`.mp3` -> 4-section student `DRAFT` -> Lecturer `PUBLISH`, plus separate lecturer-only `teaching_review`) and Part 6 (batch comparative review -> `0–100` numeric score + qualitative paragraph + anonymized peer context). Surface explicit retryable RFC 9457 errors on API failure.

### ADR-06: PostgreSQL 16 + Dual Auth Boundary (Teacher Accounts / Passwordless Student ID+Name)
- **Context:** Multiple teachers need private ownership of courses, rosters, and spreadsheets, whereas forcing 100+ freshmen to register/verify passwords stalls class check-in.
- **Decision:** Standardize on **PostgreSQL 16** everywhere, require `django.contrib.auth` login for lecturers, and identify students seamlessly via `Student ID + Full Name` paired with course roster ID matching and lecturer approval for unlisted entrants.
