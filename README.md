# SmartClass — Web-Based Classroom Teaching & AI Learning Platform

**Course:** Introduction to Software Engineering (OOP / OOD) — Ex2: Vibe Coding & Deep Designing  
**Institution:** School of Computer Science, Ariel University  
**Lecturer:** Prof. Boaz Ben-Moshe  

---

## 1. One-Sentence Overview
**SmartClass** is a lightweight (KISS), mobile-first, LLM-ready web application deployed on **Google Cloud Platform (GCP)** that streamlines live classroom attendance via a 15-second rotating QR code, real-time Q&A, instant comprehension polls, ML lecture video summarization, and peer-comparative LLM homework review.

---

## 2. Problem Statement
Current university and online teaching tools (**Moodle**, **Zoom**, and Ariel University's **"מידע אישי"**) are fragmented, high-friction, and not designed for modern AI-assisted learning:
1. **Manual Attendance Overhead:** Taking attendance in class wastes valuable lecture time, while static links or forms are easily shared with absent students on WhatsApp.
2. **High-Friction Classroom Interaction:** Students lack a simple, zero-install smartphone interface to raise questions/suggestions (live or offline) or participate in quick on-the-spot comprehension polls.
3. **Lack of Native AI/LLM Workflows:** Recorded lectures sit unwatched without structured ML summaries, and homework grading lacks automated deep feedback or cohort-wide comparative insights.

---

## 3. Project Scope & Phased Execution Plan

### In-Scope Capabilities
* **Phase 1 — Core Live Classroom Tools (KISS MVP):**
  1. **Automatic Classroom Attendance & Spreadsheet Export (MAIN FEATURE):**
     * Lecturer projects a **15-second rotating QR code** that embeds a cryptographic HMAC token directly in the URL (plus a small corner fallback widget displaying the manual join link and 4-digit rotating PIN).
     * Students scan the QR code with their smartphone camera $\to$ opens the web app $\to$ auto-registers their attendance (1-tap on first visit, zero-tap automatic check-in on subsequent visits).
     * Lecturer views a real-time attendance dashboard and exports an **online/offline spreadsheet (`.csv` and Excel `.xlsx`)** at any time.
  2. **Real-Time & Offline Comments / Suggestions Feed:**
     * Students submit questions, comments, and course suggestions both live during lecture (`LIVE` badge) and asynchronously after class (`OFFLINE` badge), with peer upvoting and lecturer pin/resolve controls.
  3. **On-the-Spot (KISS) Instant Polls:**
     * Lecturer launches 1-click preset or custom polls; students vote instantly on their phones; live percentage bar charts update on the projector screen.
* **Phase 2 — AI / LLM Learning Tools:**
  4. **ML Class Video / Recording Summary:**
     * Lecturer uploads a class recording transcript or media file (Zoom, Google Meet, Google Classroom) to generate an automated ML summary, key concepts list, and action items.
  5. **Deep LLM Homework Review & Peer Comparison:**
     * Students and lecturers receive an in-depth LLM evaluation of homework submissions, including cohort-wide comparative analysis (identifying common misconceptions, unique solutions, and relative quality).

### Explicit Out-of-Scope Boundaries (Non-Goals)
Per the Ex2 assignment guidelines, the following are **explicitly out of scope**:
* **NO** integration with **Moodle**.
* **NO** direct API integration with **Zoom** (offline/uploaded recordings or transcripts are processed directly).
* **NO** integration with Ariel University's **"מידע אישי"** student portal.
* **NO** native iOS/Android app store installation required (100% mobile web browser based).

---

## 4. Software Engineering Documentation Chain (`docs/`)

Following the **Docs-as-Code** and **Traceability** methodology from Lectures 1–4, every architectural decision, requirement, class, and test is documented and cross-linked below:

| Deliverable # | Document | Purpose & Contents |
| :--- | :--- | :--- |
| **To-Do #1** | [`README.md`](./README.md) | Problem statement, project scope, quickstart, and repository map. |
| **To-Do #2** | [`docs/tools.md`](./docs/tools.md) | Comparative technical tools report backed by real-life empirical benchmarks. |
| **To-Do #3** | [`docs/sow.md`](./docs/sow.md) | **Scope of Work (SoW):** Objectives, deliverables, in/out scope, milestones, PERT estimates, Risk Register, and RACI matrix. |
| **To-Do #4 & #5** | [`docs/srs.md`](./docs/srs.md) | **Software Requirements Specification (SRS) & Use Cases:** Testable Functional (`REQ-*`) and Non-Functional (`NFR-*`) requirements integrated with 6-part Use Cases (`UC-*`), UML Use Case & Activity diagrams, and Gherkin user stories. |
| **To-Do #6** | [`docs/sdd.md`](./docs/sdd.md) | **System Design Document (SDD):** C4 Level 1–3 architecture diagrams, GCP Cloud Run topology, and ADRs. |
| **To-Do #7** | [`docs/edd.md`](./docs/edd.md) | **Engineering Design Document (EDD):** Low-level UML Class Diagrams, Sequence Diagrams, State Machine, DB schema, and REST API specs (RFC 9457). |
| **To-Do #8** | [`docs/stp-std.md`](./docs/stp-std.md) | **Testing Strategy (STP & STD):** Test plan, class-level test descriptions, concurrency tests, and full **Requirements Traceability Matrix (RTM)**. |

---

## 5. Quick Start (Container-Only Execution & GCP Cloud Run)

All development, testing, and deployment run exclusively inside **Docker containers** (zero host Python/venv dependencies required).

### Local Container Execution (Docker Compose)
```bash
# 1. Build and start the containerized web application
docker compose up --build

# 2. Run the automated test suite inside the container
docker compose run --rm web python manage.py test

# 3. Open the app in your browser
open http://localhost:8000
```

### GCP Cloud Run Deployment
```bash
gcloud run deploy smartclass \
  --source . \
  --region me-west1 \
  --allow-unauthenticated
```

---

## 6. Repository Structure
```text
Smart Class/
├── README.md                              # Project front door, problem & scope
├── docs/                                  # Complete Software Engineering document chain
│   ├── tools.md                           # Technical tools benchmark report
│   ├── sow.md                             # Scope of Work
│   ├── srs.md                             # Software Requirements Spec & Use Cases
│   ├── sdd.md                             # System Design Document (Architecture)
│   ├── edd.md                             # Engineering Design Document (Low-Level UML)
│   └── stp-std.md                         # Testing Strategy & Traceability Matrix
├── smartclass/                            # Django project configuration
├── classroom/                             # Core application (Models, Services, Views, Tests)
├── Dockerfile                             # Production container image (Python 3.12-slim)
├── compose.yaml                           # Local containerized development & test orchestration
└── requirements.txt                       # Pinned Python dependencies
```
