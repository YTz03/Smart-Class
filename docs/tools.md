# Technical Tools & Architecture Spike Report (To-Do #2)

**Project:** SmartClass — Web-Based Teaching Tool  
**Deliverable:** Ex2 To-Do #2 ("Perform a technical-related tools report — make sure to test in real life with any suggested tool")  
**Status:** Verified with Hands-On Empirical Spikes  

---

## 1. Executive Summary
Per Lecture 03a (*"Key technology choices backed by spikes or prototypes"*) and Ex2 To-Do #2, every core technology candidate for **SmartClass** was evaluated against alternatives and **tested in real life** before finalizing the architecture. All development, testing, and production deployments execute exclusively inside **Docker containers** (`python:3.12-slim`), ensuring 100% parity between local testing and **Google Cloud Platform (GCP Cloud Run)** with zero host OS or virtual environment drift.

Our primary selection criteria follow **KISS (Keep It Simple, Stupid)** and **Lecture 04a's 8 Principles for Efficient, Robust Web Apps**:
1. Zero client installation for students (mobile browser only).
2. Container-first stateless execution (`Docker` + `Gunicorn`) for local dev and **GCP Cloud Run**.
3. Sub-millisecond token validation and spreadsheet export.
4. Strict database-level concurrency protection against duplicate check-ins (`HTTP 409 Conflict`).

---

## 2. Tool Selection Matrix & Alternatives Considered

| Layer | Selected Tool | Alternatives Considered | Why Selected & Why Alternatives Were Rejected |
| :--- | :--- | :--- | :--- |
| **Web Backend Framework** | **Python Django 5.2 LTS** | Django 4.2 (EOL), FastAPI, Node.js (Express), Flask | **Selected:** Current LTS supported until April 2028; built-in ORM with declarative `UniqueConstraint` and atomic `F()` expressions, built-in lecturer authentication/admin, CSRF/XSS security middleware out of the box, and native template engine.<br/>**Rejected:** Django 4.2 reached EOL in April 2026 (security risk per Lecture 04a Slide 18); Flask requires assembling ORM + migrations + auth manually; separate React + FastAPI split adds CORS and dual-build overhead that violates KISS. |
| **Frontend & Live Updates** | **HTML5 + Bootstrap 5 + Minimal Vanilla JS (`fetch` 2s Polling via Django Templates)** | Tailwind CSS build pipeline, React SPA + WebSockets (Django Channels + Redis) | **Selected:** Pure KISS UI — standard semantic HTML5 paired with Bootstrap 5 provides an instant, responsive mobile-first smartphone layout, crisp cards/progress bars/tables, and zero Node.js build steps; stateless 2-second JSON `fetch` polling works seamlessly on GCP Cloud Run.<br/>**Rejected:** React SPA + WebSockets require a separate Node.js build pipeline, sticky sessions, and a managed Redis broker on GCP (Lecture 04a Slide 16); Tailwind CSS requires either a CLI build watcher or extra runtime script overhead. |
| **Dynamic QR & PIN Security** | **Stateless HMAC-SHA256 Time-Bucketed Token (15s)** + **SVG QR (`qrcode`)** | Database-stored random UUIDs per 15s; Static QR Code | **Selected:** Stateless calculation (`bucket = int(time.time() // 15)`) requires **zero database writes** every 15 seconds and supports a deterministic 1-bucket grace window (`t` and `t-1`) so students scanning at second `14.8` are never falsely rejected.<br/>**Rejected:** Static QR codes can be forwarded via WhatsApp to absent students; DB-stored rotating tokens create unnecessary write load every 15s. |
| **Spreadsheet Export** | **Python `csv` (UTF-8-BOM) + `openpyxl` (`.xlsx`)** | Pandas, Google Sheets OAuth API | **Selected:** Native `csv` with UTF-8 Byte Order Mark (`\ufeff`) opens Hebrew and English names cleanly in Microsoft Excel offline in `<1 ms`; `openpyxl` produces formatted `.xlsx` sheets with zero external cloud credentials.<br/>**Rejected:** Pandas adds `>100 MB` to the Docker container image; Google Sheets API requires complex OAuth2 service account setup. |
| **Database Engine** | **PostgreSQL 16 (`postgres:16` in Docker Compose + GCP Cloud SQL)** | SQLite, MongoDB, In-Memory Dict | **Selected:** Full ACID relational guarantees (`UNIQUE(session_id, student_id)`), row-level locking, connection pooling, and **100% local-to-cloud parity** between Docker Compose (`postgres:16`) and **GCP Cloud SQL** (Lecture 04a Slide 11: *"Relational by default"*).<br/>**Rejected:** SQLite inside a Cloud Run container resets whenever containers scale down or restart; MongoDB lacks strict relational constraints; in-memory state loses data on restarts. |
| **Cloud Hosting** | **Google Cloud Run (Containers / PaaS)** | AWS EC2 (IaaS), Heroku | **Selected:** Automatically provides a public `https://` URL (required for smartphone camera QR scanning over 4G/5G in class), scales to zero when idle, and deploys from a single `Dockerfile` (Lecture 04a Slide 4). |
| **AI / LLM Engine (Phase 2)** | **Google Gemini API (`gemini-2.5-flash`) + Deterministic Fallback** | OpenAI API only, Local Ollama | **Selected:** Native multimodal/long-context window handles full lecture transcripts and multi-student homework comparisons rapidly and cheaply on GCP; deterministic fallback guarantees the live class demo succeeds even offline. |

---

## 3. Real-Life Empirical Spike Results (Executed Inside Docker Containers)

To validate every suggested tool before writing production code (Ex2 To-Do #2 & Lecture 03a Slide 6), we executed two real-life empirical spikes **exclusively inside Docker containers** (`python:3.12-slim` and `postgres:16`).

### Spike 1: Containerized App Stack, HMAC Tokens, SVG QR & Spreadsheets (`python:3.12-slim`)
* **Test Environment:** Official `python:3.12-slim` Docker image running `Django 5.2.19`, `psycopg 3.3.8`, `qrcode 8.2`, `openpyxl 3.1.5`, `gunicorn 27.0.0`, and `whitenoise 6.12.0`.
* **Measured Results:**
  ```text
  === SMARTCLASS CONTAINERIZED TOOLKIT SPIKE (python:3.12-slim) ===
  Django version     : 5.2.19
  psycopg version    : 3.3.8
  qrcode version     : 8.2
  openpyxl version   : 3.1.5
  gunicorn version   : 27.0.0
  whitenoise version : 6.12.0
  [1] HMAC 15s Token + 4-Digit PIN (10000 ops): 13.07 ms (1.31 us/op)
      Sample Token: fd7882dc3180 | Sample 4-Digit PIN: 6195
  [2] qrcode SVG generation (100 QRs): 339.63 ms (3.40 ms/QR)
      Sample SVG size: 9018 bytes | Valid SVG: True
  [3] CSV Export (200 students, UTF-8-BOM): 14549 bytes in 0.20 ms
  [4] openpyxl .xlsx Export (200 students, bilingual): 9776 bytes in 6.78 ms
  ```
* **Engineering Conclusions:**
  * **Zero-DB QR/PIN Rotation:** Generating 10,000 rotating tokens & 4-digit PINs takes `13.07 ms` (`1.31 µs/op`), eliminating background cron jobs.
  * **Real-Time SVG QR Rendering:** Generating an inline `<svg>` QR code with the embedded URL token takes only **`3.40 ms`** (`9,018 bytes`).
  * **Instant Bilingual Spreadsheet Export:** Generating a 200-student English/Hebrew (`סטודנט`) attendance sheet takes **`0.20 ms`** for UTF-8-BOM CSV and **`6.78 ms`** for a full `.xlsx` Excel workbook in memory (100% stateless).

### Spike 2: PostgreSQL 16 Container Concurrency & Race-Condition Stress Test (`postgres:16`)
* **Test Environment:** Ephemeral `postgres:16` (`PostgreSQL 16.15`) container networked over Docker bridge to a `python:3.12-slim` client running `psycopg 3.3.8` with a 16-thread `ThreadPoolExecutor`.
* **Test Scenario:** Fire **70 simultaneous check-in requests** in parallel:
  * **50 unique students** scanning the QR code at the exact same millisecond.
  * **20 parallel duplicate requests** for the same student (`student_id = 300000001`) racing simultaneously.
* **Measured Results:**
  ```text
  === POSTGRESQL 16 CONCURRENCY SPIKE (PostgreSQL 16.15) ===
  70 parallel requests (50 unique + 20 duplicate races): 113.39 ms
  Results -> 201 Created: 50 | 409 Conflict: 20 | Total DB rows: 50
  ```
* **Engineering Conclusion:** Enforcing `UNIQUE(session_code, student_id)` at the PostgreSQL 16 database level processed all 70 concurrent requests over a container network in **`113.39 ms`** (`~1.62 ms/request`), committing all 50 unique students while rejecting 100% of the 20 concurrent duplicate race attempts (`UniqueViolation` $\to$ `HTTP 409 Conflict`) with **zero duplicate rows**.

---

## 4. Final Verified Technology Stack Summary
1. **Container & Runtime:** **Docker** (`python:3.12-slim`) + Docker Compose for all local development, automated testing, and GCP Cloud Run deployment (no host venv/dependencies).
2. **Database:** **PostgreSQL 16** (`postgres:16` container in Docker Compose locally; **GCP Cloud SQL** in production via `DATABASE_URL`).
3. **Web Framework:** **Django 5.2 LTS** (supported through April 2028) + **Gunicorn 27.0** WSGI server + **WhiteNoise 6.12** static file serving.
4. **Frontend:** **HTML5 + Bootstrap 5** + minimal vanilla JS (`fetch` 2s polling) rendered by Django Templates.
5. **QR Code Engine:** `qrcode 8.2` (SVG generation) + stateless `hmac`/`hashlib` 15-second rotating token & 4-digit PIN generator with a 1-bucket (`30s` total) sliding grace window.
6. **Spreadsheet Engine:** Python `csv` (UTF-8-BOM) + `openpyxl 3.1.5` (`.xlsx` workbook export).
7. **AI / LLM Integration (Phase 2):** Google Gemini REST API (`gemini-2.5-flash`) with structured JSON schema output and offline fallback analyzer.
