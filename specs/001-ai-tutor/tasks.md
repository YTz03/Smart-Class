# Tasks: AI Tutor

**Input**: Design documents from `/specs/001-ai-tutor/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/, quickstart.md

**Tests**: Required for every requirement by Principle VII of the constitution. They are written
alongside the code of each phase. A phase is finished only when the whole suite passes in Docker.

**Organization**: Tasks are grouped by user story, so each story can be built and tested on its own.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run at the same time as other [P] tasks next to it (different files, no waiting)
- **[Story]**: The user story the task belongs to (US1 to US4)

## Path Conventions

App code is in `classroom/`, settings in `smartclass/`. Field rules are defined only in
[data-model.md](data-model.md), endpoints in [contracts/http-api.md](contracts/http-api.md) and AI
replies in [contracts/ai-output.md](contracts/ai-output.md).

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: A safe, repeatable Docker setup

- [X] T001 [P] Create `.dockerignore` that keeps `.env`, `.git`, `.claude`, `.specify`, `specs`, `docs`, `.DS_Store` and caches out of the image
- [X] T002 [P] Move direct dependencies to a new `requirements.in`, add `pypdfium2`, and generate `requirements.txt` with exact versions inside Docker
- [X] T003 Update `smartclass/settings.py`: debug off by default, refuse to start without `SECRET_KEY` when debug is off, secure cookies when debug is off, and the tutor settings from the Settings table in `data-model.md`
- [X] T004 Update `Dockerfile` and `docker-compose.yml`: Gunicorn with several threads per process (2 processes of 40 since T045), debug on only through Compose for local work, no built-in secret in Compose, and a build-only `SECRET_KEY` value for `collectstatic` that is not kept in the image; update `.env.example` (after T003)
- [X] T005 Rebuild with `docker-compose.yml`, confirm the existing suite in `classroom/tests.py` still passes, and confirm that `/app/.env` is not in the image (after T001 to T004)

**Checkpoint**: The app starts from a clean build and behaves as before

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Identity, data models and shared classes that the stories need

**⚠️ CRITICAL**: No user story work can begin until this phase is complete

- [X] T006 Change `_get_student_id_from_request` in `classroom/views.py` to use only the signed cookie, ignore `student_id` and `author_id` sent to student endpoints, and use `portal=student` to choose the student view; keep identification forms, `identify/` and `checkin/` working
- [X] T007 Remove student IDs from requests in `classroom/templates/classroom/student_portal.html` and `classroom/templates/classroom/student_homework.html`, except for identify and check-in, and make sure identification finishes before the first refresh (after T006)
- [X] T008 Create `classroom/conftest.py` and `classroom/testing.py` with shared test helpers (a student client identified by cookie, a course with students, a fake Gemini) and update `classroom/tests.py` to identify students through the cookie; add tests that a different ID in a request is ignored in Q&A, votes, live state, homework review and submission deletion (after T006)
- [X] T009 Add the models `LessonMaterial`, `TutorConversation`, `TutorMessage`, `TutorDailyUsage` and `ConfusionSummary` to `classroom/models.py` with their unique constraints and `classroom/migrations/0008_ai_tutor.py`; do not register them in `classroom/admin.py`. Follow `data-model.md` for the required links `LessonMaterial.session`, `TutorConversation.session`, `TutorMessage.conversation` and `ConfusionSummary.session`; `LessonMaterial.name`, `LessonMaterial.content_type`, `LessonMaterial.size`, `LessonMaterial.pages`; `TutorConversation.student_id`, `TutorConversation.browser_key_hash`, `TutorConversation.pending_request_id`, `TutorConversation.pending_since`, `TutorConversation.draft_id`; `TutorMessage.role`, `TutorMessage.request_id`, `TutorMessage.references`; `TutorDailyUsage.student_id`, `TutorDailyUsage.day`, `TutorDailyUsage.count`; `ConfusionSummary.status`, `ConfusionSummary.topics`, `ConfusionSummary.finished_at`
- [X] T010 [P] Create `DocumentTextExtractor` in `classroom/services/document_text.py`: numbered pages from PDF (`pypdfium2`) and PowerPoint, page count, and clear errors for unreadable files
- [X] T011 [P] Create `GeminiClient` in `classroom/services/gemini_client.py` by moving the backup-model logic out of `classroom/services/gemini_ai.py`, adding a total time limit and a limit per attempt from the Settings table in `data-model.md` to every AI call, including lecture summaries and grading; otherwise keep their behavior
- [X] T012 Update `classroom/services/homework_docs.py` to use `DocumentTextExtractor` for PDF and PowerPoint without changing how homework uploads behave (after T010)
- [X] T013 [P] Add the tutor errors from the Errors table in `contracts/http-api.md` to `classroom/services/errors.py`
- [X] T014 [P] Test page numbers, a Hebrew PDF, speaker notes, and corrupt, scanned and password-protected files in `classroom/test_document_text.py` (after T010)
- [X] T015 [P] Test backup models, time limits for every kind of AI call, and failures in `classroom/test_gemini_client.py` (after T011)
- [X] T016 Replace student names and IDs with neutral labels in homework grading in `classroom/services/gemini_ai.py`, match the results back to students in code, and test in `classroom/test_grading_privacy.py` that no name or ID from the app's records is sent and that every student gets their own result (after T011)
- [X] T017 Repair `classroom/management/commands/seed_demo.py` with valid student IDs, and add a test in `classroom/test_seed_demo.py` that it works on an empty database and can run twice

**Checkpoint**: Identity comes only from the cookie, all existing tests pass, and stories can begin

---

## Phase 3: User Story 1 - Lecturer adds lesson materials (Priority: P1)

**Goal**: The lecturer adds lesson files and students can download them

**Independent Test**: Upload a slide file, see it as ready, and download the identical file as a student

### Implementation for User Story 1

- [X] T018 [US1] Create `LessonMaterialService` in `classroom/services/lesson_materials.py`: check, store, list and remove files, with the lesson locked while limits are checked. Follow `data-model.md` for `LessonMaterial.data`, `LessonMaterial.pages`, `LessonMaterial.page_count` and `LessonMaterial.text_length`, and its limits per lesson
- [X] T019 [US1] Create `classroom/tutor_views.py` with the four `materials/` endpoints from `contracts/http-api.md` and add their routes to `classroom/urls.py` (after T018)
- [X] T020 [P] [US1] Create `classroom/templates/classroom/_lecturer_lesson_materials.html` with upload, list, remove, pages without text, and the always-visible download warning, and include it in `classroom/templates/classroom/lecturer_session.html` (after T019)
- [X] T021 [P] [US1] Create `classroom/templates/classroom/_student_lesson_materials.html` with download links, available during and after the lesson, and include it in `classroom/templates/classroom/student_portal.html` (after T019)
- [X] T022 [US1] Export the new services in `classroom/services/__init__.py` and add a sample lesson file to `classroom/management/commands/seed_demo.py`

### Tests for User Story 1

- [X] T023 [US1] Test FR-001 to FR-005 in `classroom/test_lesson_materials.py`: types, size, file and text limits, two uploads at once, scans, another lecturer, a student without access, exact download, and the warning on the page

**Checkpoint**: Lesson files work without the tutor

---

## Phase 4: User Story 2 - Student asks and understands (Priority: P1) 🎯 MVP

**Goal**: A student asks free questions in an open lesson and gets clear answers with real references

**Independent Test**: In an open lesson with files, ask about one slide and get a correct answer that
names that slide

### Implementation for User Story 2

- [X] T024 [US2] Add the browser key cookie to `classroom/views.py`: create it when needed, and delete it when the student clears or changes identity. Follow `data-model.md` for `TutorConversation.browser_key_hash`
- [X] T025 [US2] Create `TutorService` in `classroom/services/tutor.py` with chat loading and deletion, and with reserving and returning daily messages, including one left by an unfinished request. Follow `data-model.md` for `TutorDailyUsage.day` and `TutorDailyUsage.count`
- [X] T026 [US2] Add answering to `TutorService` in `classroom/services/tutor.py`: the prompt from `contracts/ai-output.md` without names or IDs, checked references, one retry, two short transactions around the AI call, one answer at a time, and the limit on parallel answers. Follow `data-model.md` for `TutorMessage.body`, `TutorMessage.request_id`, `TutorMessage.kind`, `TutorMessage.references`, `TutorConversation.pending_request_id` and `TutorConversation.pending_since` (after T025)
- [X] T027 [US2] Create `LessonClosingService` in `classroom/services/lesson_closing.py` with opening and closing that delete all chats of the lesson in the same transaction, and use it in `toggle_session_status_view` in `classroom/views.py`
- [X] T028 [US2] Add `GET` and `DELETE tutor/` and `POST tutor/messages/` from `contracts/http-api.md` to `classroom/tutor_views.py` and `classroom/urls.py` (after T024 and T026)
- [X] T029 [US2] Add only `tutor_available` to the live state in `classroom/views.py`
- [ ] T030 [US2] Create `classroom/templates/classroom/_student_tutor.html` with the first-use notice, chat, AI label, references, remaining messages, delete, errors that keep the typed text, a link to the normal Q&A when an answer is not covered, and automatic text direction; show replies as plain text (after T028)
- [ ] T031 [US2] Add the "AI Tutor" tab to `classroom/templates/classroom/student_portal.html`, visible only while the lesson is open, cleared when it closes, and with a message that explains why it is unavailable; add an "AI Tutor" button for open lessons to `classroom/templates/classroom/student_course_detail.html` (after T029 and T030)

### Tests for User Story 2

- [X] T032 [US2] Test answering in `classroom/test_ai_tutor.py` (FR-006 to FR-013, FR-021, FR-025): access, open lesson only, no files, all files sent, earlier messages, false references removed, not covered with the Q&A link, "thanks" treated as conversation, files changed during a chat, language rule, AI label, no name or ID in any AI request, and hidden instructions
- [X] T033 [US2] Test limits and failures in `classroom/test_ai_tutor.py` (FR-014, FR-015): empty and too long messages, the limit with messages sent together, a failure not counted, a message returned after an unfinished request, a repeated request, busy, and time limit (after T032)
- [X] T034 [US2] Test privacy and closing in `classroom/test_ai_tutor.py` (FR-022 to FR-024, FR-026, SC-009): another browser, identity change, notice, deletion, chats gone at closing, an answer that arrives after closing, and an empty chat after reopening (after T033)
- [X] T035 [US2] Add an optional live Gemini test to `classroom/test_ai_tutor.py` with one covered and one uncovered question, and record in `specs/001-ai-tutor/research.md` whether the 12-second limit is accepted (after T034)

**Checkpoint**: First complete version. Try it with real course slides before continuing

---

## Phase 5: User Story 3 - Still confused, ask the lecturer (Priority: P2)

**Goal**: A chat becomes a clear question in Q&A, only after the student approves it

**Independent Test**: Request a draft, edit it, approve it, and find exactly that text once in Q&A

### Implementation for User Story 3

- [X] T036 [US3] Add drafting and approval to `classroom/services/tutor.py`: a draft counts as one message, works once, and is posted through the existing `ClassroomInteractionService`. Follow `data-model.md` for `TutorConversation.draft_id`
- [X] T037 [US3] Add `POST tutor/draft/` and `POST tutor/draft/approve/` from `contracts/http-api.md` to `classroom/tutor_views.py` and `classroom/urls.py` (after T036)
- [X] T038 [US3] Add "Ask the lecturer" to `classroom/templates/classroom/_student_tutor.html`: editable draft, approve, cancel, the option to be anonymous to classmates, and the note that the lecturer sees who asked; when an answer is not covered, offer it instead of the plain Q&A link (after T037)

### Tests for User Story 3

- [X] T039 [US3] Test FR-009, FR-016 to FR-018 and SC-007 in `classroom/test_tutor_drafts.py`: nothing posted before approval, exact edited text, posted once with a double tap, replaced draft, anonymity, closed lesson, and AI failure

**Checkpoint**: The tutor connects students to the lecturer

---

## Phase 6: User Story 4 - Lecturer sees what confused students (Priority: P3)

**Goal**: Closing a lesson gives the lecturer an anonymous summary of unclear topics

**Independent Test**: Three students ask about one topic; close the lesson; see the topic, the count of 3
and the slides, with no chats left

### Implementation for User Story 4

- [X] T040 [US4] Extend closing in `classroom/services/lesson_closing.py`: copy student messages with neutral labels before deletion, add a summary row at every closing described in `data-model.md`, and start a background thread after the transaction is saved. Follow `data-model.md` for `ConfusionSummary.status`
- [X] T041 [US4] Create the summary in `classroom/services/lesson_closing.py`: Gemini call with one retry and the summary time limit, no call when there are no messages, and the checks from `contracts/ai-output.md` for student counts, pages, names, IDs and quotes. Follow `data-model.md` for `ConfusionSummary.topics`, `ConfusionSummary.status` and `ConfusionSummary.finished_at` (after T040)
- [X] T042 [US4] Add `GET confusion-summaries/` from `contracts/http-api.md` to `classroom/tutor_views.py` and `classroom/urls.py`, showing a summary still pending after 5 minutes as failed (after T041)
- [X] T043 [US4] Create `classroom/templates/classroom/_lecturer_confusion_summary.html` with preparing, ready, not enough activity and failed states, and include it in `classroom/templates/classroom/lecturer_session.html` (after T042)

### Tests for User Story 4

- [X] T044 [US4] Test FR-019, FR-020, FR-027 and SC-008 in `classroom/test_lesson_closing.py`: counts per student, fewer than 3 hidden, one student in two browsers, names, IDs and quotes dropped, deleted messages left out, a closing with no messages, owner only, closing that does not wait, retry, failure, and a second summary after reopening

**Checkpoint**: All four stories work

---

## Phase 7: Polish & Cross-Cutting Concerns

**Purpose**: Prove that it works and finish the course project material

- [X] T045 [P] Create a load test in `scripts/tutor_load_test.py` with a fake AI that waits 10 seconds, run it in Docker with 30 students, and record check-in and poll times for SC-010 in `specs/001-ai-tutor/evaluation.md`
- [ ] T046 [P] Write at least 20 questions about real course slides, 5 or more of them not covered, and record correctness, references, honesty and answer times for SC-002 to SC-005 in `specs/001-ai-tutor/evaluation.md` (needs real slides and a person who knows the subject)
- [X] T047 Go through all the manual checks in `specs/001-ai-tutor/quickstart.md` at phone and desktop size, in Hebrew and English, and fix what fails
- [ ] T048 Run the student trial with at least 5 students and add the ratings for SC-001 and SC-006 to `specs/001-ai-tutor/evaluation.md` (needs people)
- [X] T049 [P] Update `docs/srs.md` with use case `UC-08`, tutor requirements and scenarios, and `docs/sow.md` with the new scope and risks
- [X] T050 [P] Update `docs/sdd.md` with the new components and design decisions, `docs/edd.md` with the class diagram, sequences and API, and `docs/tools.md` with `pypdfium2` and the Gemini and Cloud Run notes
- [X] T051 [P] Update `docs/stp-std.md` with the new test cases and the traceability table
- [X] T052 Update `README.md` with the tutor, setup changes, test count, results and known limitations, including homework grades published without approval, old grades after a resubmission, and student login (after T045 to T051)
- [X] T053 Run the full suite, the missing-migration check and a clean build in Docker, and record the results in `specs/001-ai-tutor/evaluation.md`

---

## Dependencies & Execution Order

### Phase Dependencies

```text
Setup ─► Foundational ─► US1 materials ─► US2 tutor (MVP) ─┬─► US3 ask the lecturer ─┬─► Polish
                                                          └─► US4 summary ──────────┘
```

### User Story Dependencies

- **US1**: needs only the foundation.
- **US2**: needs US1, because the tutor answers from the files.
- **US3** and **US4**: each needs US2, but not the other.

### Within Each User Story

- Services, then endpoints, then pages. Tests are written alongside and must pass before moving on.

### Parallel Opportunities

- **Setup**: T001 and T002.
- **Foundational**: T010, T011 and T013 together, then T014 and T015 together.
- **US1**: T020 and T021, after T019.
- **US3 and US4**: can be built side by side, but `tutor_views.py` and `urls.py` must be edited by one
  person at a time.
- **Polish**: T049, T050 and T051; T045 alongside T046 if results are written one at a time.

## Parallel Example: Foundational

```text
Together: T010 document_text.py | T011 gemini_client.py | T013 errors.py
Then:     T014 test_document_text.py | T015 test_gemini_client.py
```

## Implementation Strategy

### MVP First

1. Finish Phases 1 to 4.
2. **Stop and check** with one or two real course files, including a Hebrew PDF.
3. This version is already good enough to demonstrate.

### Incremental Delivery

Add US3, then US4. If time is short, US4 can be dropped without breaking anything else.

### Commits

Each phase is one commit on `dev`, made only after the project owner approves the changes and message.

## Notes

- T046 and T048 need the project owner: real slides, someone to judge the answers, and students.
- Tests never call the real Gemini, except the optional live tests.
