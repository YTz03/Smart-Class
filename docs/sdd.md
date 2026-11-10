# System Design Document (SDD) & Main Software Components (To-Do #6)

**Project:** SmartClass — Web-Based Teaching & AI Learning Tool  
**Standard:** Lecture 01a C4 Model & Lecture 02a SDD Architecture Standard  
**Traces To:** [`docs/srs.md`](./srs.md)  

---

## 1. Architectural Context (C4 Level 1 — System Context Diagram)

At the highest level (C4 Level 1), **SmartClass** sits between two human actors (**Lecturer** and **Student**) and one external service (**Google Gemini LLM API**). Per Ex2 Guidelines, it explicitly avoids coupling to legacy university portals (Moodle, Zoom API, or "מידע אישי").

```mermaid
flowchart LR
    Lecturer["💻 Lecturer<br/>(Desktop Browser connected to Classroom Projector)"]
    Student["📱 Student<br/>(Smartphone Browser via 4G/5G or Wi-Fi)"]
    SmartClass[["🏛️ SmartClass Web System<br/>(Hosted on GCP Cloud Run)"]]
    Gemini["🤖 Google Gemini LLM API<br/>(External AI Service)"]

    Lecturer -->|"1. Creates sessions, projects 15s QR,<br/>launches polls, exports CSV/XLSX"| SmartClass
    Student -->|"2. Scans 15s QR to check in,<br/>posts Q&A, votes in polls, submits HW"| SmartClass
    SmartClass -->|"3. Sends lecture transcripts &<br/>anonymized HW for ML analysis"| Gemini
```

---

## 2. Container Architecture (C4 Level 2 — Containers & Deployment on GCP)

Following Lecture 04a Slide 2 & Slide 4 (*"Containers / PaaS — Cloud Run"*), the system is architected around a **stateless Django + Gunicorn application container** backed by a relational ACID database.

```mermaid
flowchart TB
    subgraph ClientDevices["Client Devices"]
        LBrowser["💻 Lecturer Desktop Browser<br/>(Projector Dashboard + Live Charts)"]
        SBrowser["📱 Student Mobile Browser<br/>(Camera QR Scan + LocalStorage Identity)"]
    end

    subgraph GCP["Google Cloud Platform (me-west1 / europe-west1)"]
        LB["🔒 GCP HTTPS Load Balancer & TLS Termination"]
        
        subgraph CloudRun["GCP Cloud Run Container (Stateless Autoscaled Instance)"]
            Gunicorn["⚙️ Gunicorn WSGI Server (Worker Processes)"]
            WhiteNoise["📦 WhiteNoise Static Asset Middleware (Bootstrap 5)"]
            DjangoApp["🐍 Django 5.2 LTS Application Tier (HTML5 Templates + REST API)"]
        end

        DB[("🗄️ PostgreSQL 16 Database<br/>(postgres:16 in Docker Compose / GCP Cloud SQL)<br/>ACID + UniqueConstraints")]
    end

    ExtLLM["☁️ Google Gemini API<br/>(HTTPS REST)"]

    LBrowser <-->|"HTTPS (HTML + 2s JSON Polling)"| LB
    SBrowser <-->|"HTTPS (QR URL Scan + JSON REST)"| LB
    LB --> Gunicorn
    Gunicorn --> WhiteNoise
    Gunicorn --> DjangoApp
    DjangoApp <-->|"Parameterized SQL + Atomic F()"| DB
    DjangoApp <-->|"Bounded Timeout HTTPS Call"| ExtLLM
```

---

## 3. Component Decomposition (C4 Level 3 — Main Software Components)

Inside the `classroom` Django container, responsibilities are cleanly decomposed into **6 cohesive software components** following the **Controller $\to$ Service $\to$ Model/Repository** layered architecture:

```mermaid
flowchart TB
    subgraph Presentation["1. Presentation & Routing Layer (views.py & urls.py)"]
        WebViews["Web UI Controllers<br/>(Lecturer Dashboard, Projector View, Student Hub)"]
        RestAPI["REST API Controllers (/api/v1/...)<br/>(RFC 9457 Problem Details Error Handler)"]
    end

    subgraph DomainServices["2. Core Domain Service Components (services.py)"]
        C1["Component A: AttendanceTokenService<br/>• 15s HMAC-SHA256 Token & 4-Digit PIN<br/>• 1-Bucket Grace Window Validator<br/>• SVG QR Code Generator"]
        C2["Component B: AttendanceRegistrationService<br/>• Atomic Check-In & Duplicate Guard<br/>• Signed Device-Lock Verification"]
        C3["Component C: SpreadsheetExportService<br/>• Streaming UTF-8-BOM CSV Builder<br/>• Styled OpenPyXL (.xlsx) Generator"]
        C4["Component D: ClassroomInteractionService<br/>• Live/Offline Q&A Feed & Atomic Upvotes<br/>• Instant Poll Creation & Atomic Voting"]
        C5["Component E: AIService (Phase 2)<br/>• Lecture Video/Transcript Summarizer<br/>• Deep Homework Review & Cohort Comparator<br/>• Graceful Offline Fallback Engine"]
    end

    subgraph DataLayer["3. Persistence & Domain Model Layer (models.py)"]
        ORM["Django ORM Models & Constraints<br/>(Course, LectureSession, AttendanceRecord,<br/>Comment, Poll, PollOption, PollVote,<br/>HomeworkAssignment, HomeworkSubmission)"]
    end

    WebViews --> C1 & C2 & C3 & C4 & C5
    RestAPI --> C1 & C2 & C3 & C4 & C5
    C1 & C2 & C3 & C4 & C5 --> ORM
```

### Detailed Responsibility of Each Software Component

| Component ID | Component Name | Allocated SRS Requirements | Key Responsibilities & Interfaces |
| :--- | :--- | :--- | :--- |
| **COMP-01** | **`AttendanceTokenService`** | `REQ-ATT-02`, `REQ-ATT-03`, `NFR-SEC-01` | Deterministically computes the 15-second rotating `HMAC-SHA256` URL token (`12 hex chars`) and `4-digit corner PIN` from `(session.secret_seed, int(time.time() // 15))`. Validates incoming tokens against buckets `t` and `t-1` (grace window) and renders inline SVG QR codes. |
| **COMP-02** | **`AttendanceRegistrationService`** | `REQ-ATT-01`, `REQ-ATT-04`, `REQ-ATT-05`, `REQ-ATT-06`, `NFR-REL-01` | Orchestrates student check-in: checks session state, delegates token verification to `COMP-01`, checks device-lock cookie, and executes an atomic database `INSERT` guarded by `UniqueConstraint(session, student_id)`. |
| **COMP-03** | **`SpreadsheetExportService`** | `REQ-ATT-07`, `NFR-PERF-02` | Transforms a session's `AttendanceRecord` queryset into an in-memory UTF-8-BOM `.csv` stream or a formatted `.xlsx` workbook (`openpyxl`) with zero local disk state. |
| **COMP-04** | **`ClassroomInteractionService`** | `REQ-COM-01`–`03`, `REQ-POL-01`–`03` | Manages real-time/offline comments (auto-tagging `is_live` based on session state), executes atomic `F('upvotes') + 1` increments, manages active polls, and records single-vote-per-student transactions. |
| **COMP-05** | **`AIService` (Phase 2)** | `REQ-VID-01`–`02`, `REQ-HW-01`–`02`, `NFR-REL-02` | Encapsulates outbound calls to Google Gemini API with an 8-second timeout and circuit-breaker fallback to a local analytical engine for both lecture video summarization and cohort-comparative homework evaluation. |
| **COMP-06** | **`Presentation & API Layer`** | `UI-01`, `UI-02`, `API-01`, `NFR-PERF-01`, `NFR-USA-01` | Serves responsive mobile-first student and projector views using **HTML5 + Bootstrap 5** (rendered by Django Templates with minimal vanilla JS polling), plus JSON `/api/v1/` endpoints with **RFC 9457 Problem Details** error serialization. |

---

## 4. Application of Lecture 04a's 8 Principles for Robust Web Apps

1. **Stateless Services:** Neither QR tokens nor exported spreadsheets are written to local container disk; QR tokens are computed mathematically via HMAC, and spreadsheets stream directly from memory (`io.StringIO` / `io.BytesIO`).
2. **Scale Out, Not Up:** Any Cloud Run container instance can validate any 15-second QR token because `secret_seed` is stored in the shared relational database and time buckets rely on standard UTC epoch time.
3. **Deliberate Caching & Lightweight Polling:** The `/api/v1/sessions/<code>/live-state/` endpoint returns a compact JSON payload (`< 2 KB`) every 2 seconds.
4. **Idempotent & Atomic Operations:** Poll votes and attendance check-ins use strict database `UniqueConstraint`s and atomic `F()` updates so network retries never double-count a student or vote.
5. **Timeouts Everywhere:** Outbound LLM API requests enforce a strict `timeout=8.0` seconds.
6. **Graceful Degradation:** If Gemini API is unavailable or unconfigured, `AIService` seamlessly falls back to a deterministic structural analyzer so the user experience never breaks.
7. **Security Essentials:** Parameterized ORM queries prevent SQL injection; signed HTTP-only cookies enforce device binding; CSRF tokens protect mutating web forms.
8. **Observability:** Structured request logging and a `/healthz/` readiness probe endpoint for GCP Cloud Run health checks.

---

## 5. Architecture Decision Records (ADRs) — Lecture 01a & 02a Standard

### ADR-01: Stateless Time-Bucketed HMAC-SHA256 for 15s Rotating QR & PIN
* **Context:** We need a QR code (and corner 4-digit PIN) that rotates every 15 seconds to prevent students in class from forwarding links to absent friends, without hammering the database with write queries every 15 seconds or failing when a student scans at second `14.9`.
* **Alternatives Considered:**
  1. *Random DB token updated by a background cron every 15s:* Requires a separate background worker process and constant DB writes.
  2. *Stateless Time-Bucketed HMAC-SHA256 (`bucket = int(time.time() // 15)`):* Deterministic, requires 0 DB writes, and allows checking both `bucket` and `bucket - 1` in `1.72 µs`.
* **Decision:** Adopt **Stateless Time-Bucketed HMAC-SHA256** with a 1-bucket (`t` and `t-1`) grace window.

### ADR-02: 2-Second Stateless JSON Polling over Stateful WebSockets
* **Context:** The lecturer's projector screen and students' phones need live updates for attendance counts, Q&A comments, and instant polls.
* **Alternatives Considered:**
  1. *WebSockets via Django Channels + Redis:* Requires deploying and paying for a dedicated Redis instance on GCP and managing persistent stateful connections.
  2. *2-Second Async Fetch Polling against a lightweight JSON endpoint:* 100% stateless, works out-of-the-box on standard WSGI/Gunicorn and GCP Cloud Run free tier, and never suffers from dropped WebSocket reconnect bugs on mobile cellular networks.
* **Decision:** Adopt **2-Second Stateless JSON Polling**.

### ADR-03: Embedded QR Token URL + Corner 4-Digit PIN Fallback
* **Context:** Scanning a QR code should register a student automatically without typing a PIN, but students in the back row of a large auditorium might have trouble focusing their phone camera on the projector.
* **Decision:** Embed the full check-in URL + HMAC token inside the QR code (`/attend/<code>/?t=<token>`) for 0-tap/1-tap scan registration, while simultaneously displaying a compact corner badge (`Join URL + Session Code + 4-digit PIN`) derived from the exact same 15-second HMAC bucket.
