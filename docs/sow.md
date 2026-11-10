# Scope of Work (SoW) — SmartClass (To-Do #3)

**Project Title:** SmartClass: Web-Based Classroom Teaching & AI Learning Tool  
**Course:** Introduction to Software Engineering (Ex2) — Ariel University  
**Client / Sponsor:** Prof. Boaz Ben-Moshe  
**Lifecycle Model:** Hybrid Model (Formal Review Gates `[PRD -> PDR -> CDR -> TRR -> Demo]` + Iterative Implementation Phases)  

---

## 1. Objectives (Business Problem & Vision)
Traditional university software ecosystems (**Moodle**, **Zoom**, and **"מידע אישי"**) suffer from high user friction, fragmented workflows, and a lack of native AI capabilities. Lecturers lose instructional time taking attendance, students lack a unified mobile channel for real-time classroom participation, and post-lecture review (video summarization and homework evaluation) remains manual.

**Project Objective:**  
Design, document, verify, and deploy a **KISS (Keep It Simple, Stupid)**, mobile-first web application (**SmartClass**) hosted on **Google Cloud Platform (GCP)** that provides:
1. Frictionless, cheat-resistant **automatic classroom attendance** via a 15-second rotating QR code (with embedded token and corner fallback PIN) and instant **online/offline spreadsheet export**.
2. **Real-time and offline student comments/suggestions** with peer upvoting.
3. **On-the-spot (KISS) classroom polls** with live visual aggregation.
4. **ML-generated summaries** of recorded class videos/transcripts.
5. **Deep LLM homework reviews** including comparative analysis across student submissions.

---

## 2. Concrete Deliverables
To avoid the Lecture 02a pitfall of *"vague deliverables ('a working system')"*, the project delivers the following verifiable artifacts:

| Deliverable ID | Deliverable Name | Artifact Location | Description |
| :--- | :--- | :--- | :--- |
| **D-01** | Repository & Front-Door Guide | [`README.md`](../README.md) | Problem statement, project scope, quickstart commands, and documentation index. |
| **D-02** | Technical Tools Spike Report | [`docs/tools.md`](./tools.md) | Hands-on benchmark evaluation of candidate technologies tested in real life. |
| **D-03** | Scope of Work (SoW) | [`docs/sow.md`](./sow.md) | This agreement defining scope boundaries, milestones, acceptance criteria, risks, and PERT estimates. |
| **D-04 & D-05** | Software Requirements Spec (SRS) & Use Cases | [`docs/srs.md`](./srs.md) | Testable Functional (`REQ-*`) and Non-Functional (`NFR-*`) requirements unified with formal Use Cases (`UC-*`), UML Use Case & Activity diagrams, and Gherkin user stories. |
| **D-06** | System Design Document (SDD) | [`docs/sdd.md`](./sdd.md) | High-level C4 Context, Container, and Component architecture + ADRs. |
| **D-07** | Engineering Design Document (EDD) | [`docs/edd.md`](./edd.md) | Low-level UML Class Diagrams, Sequence Diagrams, State Machine, DB schema, and REST API contracts. |
| **D-08** | Testing Strategy (STP & STD) | [`docs/stp-std.md`](./stp-std.md) | Test Plan, class-level Test Descriptions, concurrency tests, and Traceability Matrix. |
| **D-09** | SmartClass Web Application | `smartclass/`, `classroom/`, `Dockerfile` | Production-ready Django web app (Phase 1 Core Classroom + Phase 2 AI Tools) running strictly inside Docker / GCP Cloud Run. |
| **D-10** | Live Class Demo & Script | `docs/demo.md` | 10-minute requirement-mapped live classroom demonstration. |
| **D-11** | Project Conclusion Report | `docs/conclusion.md` | Final retrospective, Plan vs. Actual analysis, and lessons learned. |

---

## 3. In-Scope vs. Out-of-Scope Boundaries

### 3.1 In Scope
* **Phase 1 (Core Live Classroom MVP):**
  * Lecturer session creation and projector dashboard with a **15-second rotating QR code** (encoding the direct check-in URL + HMAC token) and a **small corner fallback widget** showing the manual URL + 4-digit rotating PIN.
  * Student smartphone scan-to-register flow (1-tap initial check-in; automatic 0-tap check-in on subsequent scans via saved browser identity) with anti-spoofing device binding.
  * Live attendance roster and **online/offline spreadsheet export** in `.csv` (UTF-8-BOM) and `.xlsx` formats.
  * Real-time (`LIVE`) and asynchronous (`OFFLINE`) student Q&A / suggestion feed with upvoting and lecturer moderation.
  * On-the-spot (KISS) instant polls with atomic vote counting and live bar chart visualization.
* **Phase 2 (AI / LLM Learning Module):**
  * Upload and processing of lecture video transcripts/recordings to generate structured ML summaries.
  * Deep LLM homework evaluation comparing individual student submissions against the broader class cohort.
* **Cloud Deployment:** Containerized deployment on **Google Cloud Platform (GCP Cloud Run)**.

### 3.2 Explicitly Out of Scope (Non-Goals)
Per Ex2 Guideline #1 and Lecture 02a Slide 4 (*"No out-of-scope list = every new idea becomes 'included'"*):
1. **No Moodle Integration:** The system will not sync grades, courses, or rosters with Moodle.
2. **No Direct Zoom / Google Meet OAuth API Integration:** The system processes exported video recordings or transcripts rather than embedding inside the Zoom client.
3. **No "מידע אישי" Integration:** No connection to Ariel University's internal administrative portal or SSO.
4. **No Native Mobile App Stores:** No iOS App Store or Google Play Store binary builds; students interact strictly via their mobile web browser.

---

## 4. Milestones, Review Gates & PERT Effort Estimation

Following Lecture 03a (Slide 4 & Slide 12), the project is structured around formal review gates and estimated using the **Three-Point PERT Formula**:
$$E = \frac{O + 4M + P}{6}$$
*(where $O$ = Optimistic hours, $M$ = Most Likely hours, $P$ = Pessimistic hours)*.

| Gate / Phase | Milestone & Deliverables | Entry / Exit Criteria | $O$ (h) | $M$ (h) | $P$ (h) | Expected $E$ (h) |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| **Gate 1: PRD & SRR** | `README.md`, `tools.md`, `sow.md`, `srs.md` | **Exit:** Scope agreed; all requirements & use cases testable and assigned unique IDs. | 2.0 | 3.0 | 6.0 | **3.3 h** |
| **Gate 2: PDR & CDR** | `sdd.md`, `edd.md`, `stp-std.md` | **Exit:** Architecture approved; UML Class & Sequence diagrams baselined; every `REQ` traced to a class and test (`TC`). | 2.5 | 4.0 | 7.5 | **4.3 h** |
| **Phase 1 Build & TRR** | Core Django App: Rotating QR Attendance + CSV/XLSX Export + Live Q&A + Instant Polls + Unit/Concurrency Tests | **Exit:** 100% of Phase 1 automated tests (`STD`) passing inside Docker container; zero duplicate check-in race conditions. | 3.0 | 5.0 | 9.0 | **5.3 h** |
| **Phase 2 Build & GCP** | ML Video Summary + LLM Homework Review/Comparison + `Dockerfile` + GCP Cloud Run deployment | **Exit:** Live HTTPS URL active on GCP; all 5 features operational end-to-end. | 2.5 | 4.0 | 8.5 | **4.5 h** |
| **Gate 3: Final Demo** | `demo.md`, `conclusion.md`, Live 10-Min Class Presentation | **Exit:** Rehearsed 10-min live demo proving all requirements against acceptance criteria. | 1.0 | 1.5 | 3.0 | **1.7 h** |
| **Total** | **End-to-End Project Delivery** | **All 11 Ex2 To-Do Items Completed** | **11.0** | **17.5** | **34.0** | **19.1 h** |

---

## 5. Objective Acceptance Criteria
Each deliverable is accepted by the client/reviewer only when the following verifiable criteria are satisfied:

1. **AC-01 (Complete Documentation & Traceability):** All documents (`D-01` through `D-08`) exist in the repository, and 100% of Functional Requirements (`REQ-*`) trace forward to a Use Case (`UC-*`), a Low-Level Class (`EDD`), and an automated Test Case (`TC-*`).
2. **AC-02 (Scan-to-Register Attendance & Anti-Cheating):** Scanning the projected 15s QR code registers a student in $\le 1$ tap on first visit (and 0 taps on repeat visits), rejects expired tokens (`>30s` old) with `HTTP 403`, and prevents duplicate check-ins under concurrent load (`HTTP 409 Conflict`).
3. **AC-03 (Online/Offline Spreadsheet Export):** Clicking "Export CSV" or "Export Excel (.xlsx)" on the Lecturer Dashboard downloads a valid spreadsheet containing all checked-in students' IDs, names, timestamps, and verification methods within `<1 second`.
4. **AC-04 (Real-Time Q&A and Polls):** Student comments and poll votes appear on the Lecturer Dashboard within `<= 3 seconds` of submission.
5. **AC-05 (AI Summary & Homework Comparison):** Uploading a class transcript produces a structured summary, and triggering Homework Review generates individual feedback plus a cohort comparison summary.
6. **AC-06 (Automated Verification & Live Demo):** `docker compose run --rm web python manage.py test` passes with 0 failures, and the full flow executes within the 10-minute classroom demo window.

---

## 6. Risk Register & Mitigation Matrix (Lecture 03a Slide 13)

| Risk ID | Risk Description | Prob. | Impact | Concrete Mitigation Strategy |
| :--- | :--- | :---: | :---: | :--- |
| **R-01** | **15s QR Boundary Race Condition:** Student scans QR code at second `14.8`, and page loads at second `15.4` after QR has rotated on screen. | High | High | Implement a **1-bucket sliding grace window** in `AttendanceTokenService.verify_token_or_pin()` that accepts both `current_bucket` (`t`) and `previous_bucket` (`t-1`), giving a seamless 30-second validity window while blocking screenshots forwarded later. |
| **R-02** | **Back-Row Camera Focus Failure:** A student sitting far from the projector cannot focus their phone camera on the QR code. | Med | Med | Display a compact **Corner Fallback Widget** (`Join URL + Session Code + 4-digit rotating PIN`) alongside the QR code. |
| **R-03** | **Concurrent Check-In Burst:** 100 students scan the QR code simultaneously, causing duplicate rows or connection contention. | Med | High | Use **PostgreSQL 16** (`postgres:16` in Docker Compose / GCP Cloud SQL), enforce `UniqueConstraint(fields=['session', 'student_id'])`, and catch `IntegrityError` atomically to return `HTTP 409 Conflict`. |
| **R-04** | **External LLM API Quota / Network Outage During Demo:** Gemini API times out or hits rate limits during the live 10-minute presentation. | Med | High | Apply Lecture 04a **Graceful Degradation**: bound LLM calls with a strict timeout and include a deterministic local fallback analyzer so the demo never crashes. |
| **R-05** | **Classroom Wi-Fi Instability:** University Wi-Fi blocks local peer-to-peer laptop connections. | High | High | Host the app on **GCP Cloud Run** with a public `https://` URL so students scan over standard 4G/5G cellular data; keep a local Docker container setup + backup video as Plan B. |

---

## 7. Assumptions & RACI Responsibility Matrix (Lecture 03a Slide 14)

### Assumptions
* Students possess a smartphone with a standard camera and web browser (Safari / Chrome) and cellular/Wi-Fi connectivity.
* The classroom has a projector connected to the lecturer's laptop.

### RACI Matrix
*(R = Responsible, A = Accountable, C = Consulted, I = Informed)*

| Activity | Project Lead (Student) | AI Engineering Agent | Course Lecturer / Client |
| :--- | :---: | :---: | :---: |
| **SoW, SRS & Use Cases (`D-01`–`D-05`)** | **A, R** | **R** | **C** |
| **Architecture & UML Design (`D-06`–`D-07`)** | **A** | **R** | **I** |
| **Django Implementation & GCP Deploy (`D-09`)** | **A, R** | **R** | **I** |
| **Testing Strategy & Automated Suite (`D-08`)** | **A** | **R** | **I** |
| **10-Minute Live Classroom Demo (`D-10`)** | **A, R** | **C** | **A (Acceptance)** |
