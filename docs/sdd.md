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
    Lecturer -->|"Adds Lesson Files,<br/>Reads the Confusion Summary"| SmartClass
    Student -->|"Asks the AI Tutor,<br/>Approves Drafted Questions"| SmartClass
    SmartClass -->|"Lesson Text + Questions (AI Tutor),<br/>Labelled Messages (Confusion Summary)"| Gemini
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
    DjangoApp -.->|"After Closing a Lesson"| SummaryThread["🧵 Background Thread<br/>(same process, Confusion Summary)"]
    SummaryThread -->|"Result Row"| DB
    SummaryThread -->|"google-genai SDK"| ExtGemini
```

**Runtime facts**

- **Server:** Gunicorn with the `gthread` worker class, 2 processes of 40 threads and `--timeout 120` (`Dockerfile`). Each process runs at most 32 tutor answers at once (`TUTOR_MAX_PARALLEL_ANSWERS`), so 8 threads per process stay free for check-in and polls.
- **Dependencies:** direct dependencies are listed in `requirements.in`. `requirements.txt` is compiled from it with `uv` and pins exact versions.
- **Image contents:** `.dockerignore` keeps secrets (`.env`), Git data, `specs/`, `docs/` and caches out of the image.
- **Configuration:** `DEBUG` is off unless set. With `DEBUG` off the application does not start without `SECRET_KEY`, and session, CSRF and identity cookies are marked `Secure`. Docker Compose sets `DEBUG=True` for local development.
- **Storage:** lesson files are stored in PostgreSQL (`LessonMaterial.data`), like homework attachments.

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

    Views --> TutorViews["tutor_views<br/>(Lesson Files, Tutor Chat, Summary Endpoints)"]
    TutorViews --> MaterialSvc["LessonMaterialService<br/>(Check, Store, List, Remove Lesson Files)"]
    TutorViews --> TutorSvc["TutorService<br/>(Chats, Daily Limit, Answers, Question Drafts)"]
    Views --> ClosingSvc["LessonClosingService<br/>(Open/Close, Delete Chats, Confusion Summary)"]
    MaterialSvc --> DocText["DocumentTextExtractor<br/>(PDF/PPTX to Numbered Page Text)"]
    TutorSvc --> GeminiClient["GeminiClient<br/>(Fallback Models + Time Limits)"]
    TutorSvc --> InterSvc
    ClosingSvc --> TutorSvc
    ClosingSvc --> GeminiClient
    GeminiSvc --> GeminiClient
    MaterialSvc & TutorSvc & ClosingSvc --> ORM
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
| **`GeminiAIService`** | `services/gemini_ai.py` | Lecture summaries and homework grading on the **Google Gemini API**, called through `GeminiClient`. Submissions are sent under neutral labels. Runs Part 5 transcript/audio/video extraction into a 4-section student `DRAFT` summary plus a separate private lecturer `teaching_review` (overall assessment, strengths, areas to improve, recommendations; cleaning temporary media) and Part 6 cohort batch evaluation (auto-derived 100-point rubric for unrubricated assignments, class-wide shared-mistake detection) returning `0–100` integer scores, qualitative paragraphs, and anonymized peer context. |
| **`ProblemDetailsErrorHandler`** | `services/errors.py` | Formats all `/api/v1/*` validation, conflict, auth, CV, GitHub, and Gemini failures as RFC 9457 `application/problem+json`. |
| **`DocumentTextExtractor`** | `services/document_text.py` | Turns a PDF (`pypdfium2`) or PowerPoint (`python-pptx`, including tables, groups and speaker notes) file into numbered pages of text, or raises a clear error. Used by lesson files and homework attachments. |
| **`LessonMaterialService`** | `services/lesson_materials.py` | Checks type, size (20 MB), readable text and lesson limits (5 files, 120,000 characters), stores the file with its page text, and lists, serves and removes files. |
| **`TutorService`** | `services/tutor.py` | Per-browser tutor chats, the daily message limit, answers with checked page references, question drafts and posting an approved draft to Q&A. |
| **`LessonClosingService`** | `services/lesson_closing.py` | Opens and closes lessons, deletes chats in the closing transaction and builds the anonymous confusion summary in a background thread. |
| **`GeminiClient`** | `services/gemini_client.py` | Shared Gemini access: client creation, fallback models, time limits and structured (JSON schema) replies. |
| **Tutor views** | `tutor_views.py` | Thin HTTP layer for lesson files, tutor chat and summaries. These endpoints keep Django CSRF protection. |

---

## 4. Cross-Cutting Engineering Principles

1. **Zero-Retention Media & Photo Privacy:** Classroom headcount photos never hit disk or PostgreSQL; CV inference runs on in-memory NumPy buffers and immediately releases them. Part 5 uploaded video/audio payloads are removed right after Gemini ingestion.
2. **Stateless Token & Export Streaming:** Rolling QR SVGs, HMAC validation, CSVs (`io.StringIO`), and `.xlsx` workbooks (`io.BytesIO`) execute purely in RAM for effortless horizontal scaling on Cloud Run.
3. **2-Second Lightweight Live State Polling:** `/api/v1/sessions/<code>/live-state/` serves a compact JSON snapshot (`< 2 KB` excluding long bodies) consumed by projector and mobile templates via vanilla `fetch`.
4. **Concurrency Safety via ACID Constraints:** Check-ins and poll votes rely on PostgreSQL `UniqueConstraint`s paired with `django.db.models.F()` atomic increments—eliminating race conditions under 100+ simultaneous classroom submissions.
5. **Fail-Loud External AI Reliability (No Mock Fallback):** Every Gemini API call enforces explicit timeouts, size checks, and bounded retries; persistent outages or invalid API credentials surface retryable RFC 9457 `503`/`504` responses rather than generating synthetic placeholder reviews or summaries.
6. **Tenant Isolation & Role Boundaries:** Teachers authenticate via Django Auth and can access/export/grade only courses they own (`course.lecturer == request.user`). Students identify via `Student ID + Full Name` and receive strictly scoped views (never classmates' unmasked anonymous Q&A authors, classmates' homework source code/scores, or the lecturer's private `teaching_review`).
7. **Tutor Privacy:** The application does not send recorded names or ID numbers to Gemini. Grading and the confusion summary use neutral labels. A tutor chat opens only for the same lesson, student cookie and browser key, is not registered in the Django admin, and is deleted when the lesson closes. Text that students type or write inside their own work is not fully detectable and may still be sent.
8. **Student Identity from the Signed Cookie:** Student endpoints take the Student ID only from the signed cookie and ignore `student_id` or `author_id` in the request. Only `identify/`, `checkin/` and the identification forms accept an ID. This is not a password login.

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
- **Decision:** Use **Google Gemini API exclusively** (default `gemini-3.5-flash-lite`, overridable with `GEMINI_MODEL`; on 503/429 retry once, then fall back (at once on 404) to `gemini-3.5-flash` and `gemini-3.1-flash-lite` — still no mock/synthetic output) for Part 5 (`.vtt`/`.srt`/`.txt`/paste/`.mp4`/`.m4a`/`.mp3` -> 4-section student `DRAFT` -> Lecturer `PUBLISH`, plus separate lecturer-only `teaching_review`) and Part 6 (batch comparative review -> `0–100` numeric score + qualitative paragraph + anonymized peer context). Surface explicit retryable RFC 9457 errors on API failure.

### ADR-06: PostgreSQL 16 + Dual Auth Boundary (Teacher Accounts / Passwordless Student ID+Name)
- **Context:** Multiple teachers need private ownership of courses, rosters, and spreadsheets, whereas forcing 100+ freshmen to register/verify passwords stalls class check-in.
- **Decision:** Standardize on **PostgreSQL 16** everywhere, require `django.contrib.auth` login for lecturers, and identify students seamlessly via `Student ID + Full Name` paired with course roster ID matching and lecturer approval for unlisted entrants.

### ADR-07: Whole Lesson Text in the Prompt instead of a Vector Database
- **Context:** The tutor must answer only from the files of one lesson. A lesson is limited to 5 files and 120,000 characters of text.
- **Alternatives Rejected:** Embedding search (RAG) with a vector database (another component, and no benefit at this size); sending the original files with every question (slower, and PDF and PowerPoint would behave differently).
- **Decision:** `TutorService` sends the text of all the lesson's files, labelled by file and page, with every question. The files come first in the prompt so that its beginning stays the same between questions. Gemini returns file and page numbers, and code removes references that do not exist.
- **Consequences:** No search step can miss a relevant page. The cost of each question grows with the lesson size, so the text limit matters.

### ADR-08: Signed Browser Key with Hashed Storage for Tutor Chats
- **Context:** The student identity cookie only proves that an ID was typed, so it is not enough to protect a chat.
- **Decision:** The server creates a random key, keeps it in the signed HTTP-only cookie `smartclass_tutor_key` (`SameSite=Lax`, 7 days) and stores only its SHA-256 hash in `TutorConversation.browser_key_hash`. A chat opens only when the lesson, student ID and key all match. The cookie is deleted when the identity on the browser changes or is cleared.
- **Consequences:** Typing another student's ID on another device does not open their chat. Clearing cookies loses access to the chat. The daily limit is counted per Student ID, so students who share an ID also share the limit.

### ADR-09: Delete Chats in the Closing Transaction and Summarize from a Copy in Memory
- **Context:** Chats must not outlive the lesson, and the lecturer should still learn what confused students.
- **Alternatives Rejected:** Keeping chats until the summary is ready (needs a cleanup job and risks leaving chats behind).
- **Decision:** `LessonClosingService` locks the lesson row, copies the student messages in memory under shuffled labels (`S1`, `S2`, ...), deletes all conversations, marks the lesson closed and adds a `ConfusionSummary` row in one transaction. The summary is made from the copy, which is not stored or logged.
- **Consequences:** Deletion does not depend on the AI. An answer that arrives after closing is discarded. A lost summary cannot be generated again, because the chats no longer exist.

### ADR-10: Background Thread instead of a Task Queue
- **Context:** Closing a lesson must return at once, while the summary needs an AI call.
- **Alternatives Rejected:** Celery or a separate worker (more containers to run).
- **Decision:** Start a daemon thread after the closing transaction commits.
- **Limits:** If the process restarts or is stopped during the summary, the summary is lost. A row still `PENDING` after 5 minutes is shown as `FAILED`. On Cloud Run, the CPU must stay available after the response, which needs instance-based billing. With request-based billing the summary may be slow or fail. This has not been tested on Cloud Run yet.

### ADR-11: One Shared Gemini Client with Time Limits
- **Context:** Without time limits, a slow model and retries could hold server threads for a long time, and each feature would repeat the fallback logic.
- **Decision:** All AI calls go through `GeminiClient.generate` with a total limit and a limit per attempt. Tutor answers and drafts have 25 s in total and 12 s per attempt. The closing summary has 60 s in total for two tries. Lecture summaries and grading have 240 s in total and 120 s per attempt. A busy model (503/429) is retried once and then the next model is used. A missing model (404) or a timeout moves to the next model without a retry.
- **Consequences:** Failures reach the user as errors within a known time. No mock answer is produced (see ADR-05).

### ADR-12: Neutral Labels for Grading and the Confusion Summary
- **Context:** Names and ID numbers are not needed to grade work or to group questions.
- **Decision:** Grading sends submissions as `S1`, `S2`, ... and code matches the replies back to students. Recorded IDs, names and repository URLs of the participants are removed from the text. The confusion summary also uses labels, counts different students in code, keeps only topics raised by at least 3 students, and drops a topic whose title contains a recorded name or ID, a student label, or 6 words in a row from a message.
- **Consequences:** Privacy rules do not depend on the model following instructions. Names that are not in the application's records, and names inside an attached PDF sent to grading, are not detected.
