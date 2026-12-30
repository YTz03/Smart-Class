# Implementation Plan: AI Tutor

**Branch**: `dev` | **Date**: 2026-12-30 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/001-ai-tutor/spec.md`

## Summary

Lecturers add PDF or PowerPoint files to a lesson. While the lesson is open, students ask free
questions and get answers based on those files, with checked slide references. A student can turn the
chat into an approved Q&A question. Closing the lesson deletes the chats at once and creates an
anonymous summary for the lecturer.

The feature extends the existing Django app with five models and five focused service classes. It sends
the full lesson text to Gemini with each question, so it needs no search engine or new container.

## Technical Context

**Language/Version**: Python 3.12, Django 5.2, plain JavaScript

**Primary Dependencies**: existing `google-genai`, `python-pptx`, `pydantic`; new `pypdfium2`

**Storage**: PostgreSQL 16, including the uploaded files, as homework attachments do today

**Testing**: `pytest` with `pytest-django` in Docker, with a fake Gemini; live tests optional

**Target Platform**: Docker Compose locally, Cloud Run in production; phone and desktop browsers

**Project Type**: Web application, one Django project with server-rendered pages

**Performance Goals**: 90% of answers within 15 seconds; check-in and polls within 2 seconds while 30
students use the tutor

**Constraints**: 25 seconds at most per answer; no chat content in `live-state`; chats deleted when the
lesson closes

**Scale/Scope**: about 100 students in a lesson, 30 messages a day each, 5 files and 120,000 characters
per lesson

## Constitution Check

*Checked before research and again after design. Result: PASS, with no exceptions.*

| Principle | How the design meets it |
|---|---|
| I. Container-only | No new container. All package versions are locked in this feature |
| II. Simple first | Reuses lesson access, Q&A, Gemini and polling. One new package, justified in research 2 |
| III. Student privacy | No names or IDs sent, including in homework grading. Cookie-only identity. Chats tied to the browser. At least 3 students per topic |
| IV. People decide | Nothing reaches Q&A without approval of the exact text. Answers are labelled as AI |
| V. Honest AI | References are checked in code. Missing coverage is stated. Errors are shown, never replaced |
| VI. Logic in services | Five service classes with one job each. Views stay thin. Rules backed by database constraints |
| VII. Verification | Every requirement maps to a test area below |
| Technical constraints | Secrets, debug mode and the secret key are fixed in this feature, because it changes the Docker setup |

## Design

### Service classes

| Class | File | Responsibility |
|---|---|---|
| `DocumentTextExtractor` | `services/document_text.py` | Turn a file into numbered pages of text, or raise a clear error |
| `LessonMaterialService` | `services/lesson_materials.py` | Check, store, list and remove lesson files |
| `GeminiClient` | `services/gemini_client.py` | Call Gemini with backup models and a time limit on every call |
| `TutorService` | `services/tutor.py` | Chats, daily limit, answers, drafts and approved questions |
| `LessonClosingService` | `services/lesson_closing.py` | Open and close lessons, delete chats, create the summary |

`HomeworkDocService` and `GeminiAIService` keep their public methods and use the first and third classes.

### Asking a question

1. In a short transaction, check access, that the lesson is open and has files, and that no answer is in
   progress. Reserve one message.
2. Outside any transaction, call Gemini and check the reply.
3. In a second transaction, find the conversation again. If it is gone, the lesson closed or the student
   deleted the chat, so discard the answer. Otherwise save the question and answer together.
4. On any failure, return the reserved message and clear the "in progress" mark.

### Closing a lesson

1. In one transaction: lock the lesson, copy student messages into memory with neutral labels, delete all
   conversations, mark the lesson closed, and add a summary row: `PENDING` if at least
   3 students sent messages, otherwise `NOT_ENOUGH`.
2. If the summary is `PENDING`, start a background thread after the transaction is saved. The lecturer's page returns immediately.
3. The thread calls Gemini, retries once, applies the privacy checks and saves the result or `FAILED`.

### Pages

- **Lecturer lesson page**: a "Lesson materials" card with the download warning, and a "What confused
  students" card.
- **Student lesson page**: a materials list, and an "AI Tutor" tab that is visible only while the lesson
  is open, like Polls. The tab has its own template and script. Text stays in the box until an answer
  arrives.
- **First-use notice**: answers are AI-generated and may be wrong; the chat is deleted when the lesson
  closes; an anonymous summary is created.

## Project Structure

### Documentation (this feature)

```text
specs/001-ai-tutor/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── evaluation.md        # created in the last phase: measured results
├── contracts/
│   ├── http-api.md
│   └── ai-output.md
├── checklists/requirements.md
└── tasks.md             # created by /speckit-tasks
```

### Source Code (repository root)

```text
classroom/
├── models.py                          # edit: 5 models
├── migrations/0008_ai_tutor.py        # new
├── tutor_views.py                     # new: thin views for the new endpoints
├── views.py                           # edit: cookie-only identity, closing, live-state field
├── urls.py                            # edit: new routes
├── services/
│   ├── document_text.py               # new
│   ├── lesson_materials.py            # new
│   ├── gemini_client.py               # new, moved from gemini_ai.py
│   ├── tutor.py                       # new
│   ├── lesson_closing.py              # new
│   ├── homework_docs.py               # edit: use DocumentTextExtractor
│   ├── gemini_ai.py                   # edit: use GeminiClient, neutral labels in grading
│   ├── errors.py                      # edit: tutor errors
│   └── __init__.py                    # edit
├── templates/classroom/
│   ├── lecturer_session.html          # edit: include the two cards
│   ├── student_portal.html            # edit: include the list and tab, cookie-only calls
│   ├── student_homework.html          # edit: cookie-only calls
│   ├── student_course_detail.html     # edit: tutor button for open lessons
│   ├── _lecturer_lesson_materials.html # new
│   ├── _lecturer_confusion_summary.html # new
│   ├── _student_lesson_materials.html # new
│   └── _student_tutor.html            # new
├── management/commands/seed_demo.py   # edit: valid IDs, sample material
├── tests.py                           # edit: identify students through the cookie
├── conftest.py, testing.py            # new: shared test helpers
├── testdata/                          # new: Hebrew PDF sample
├── test_seed_demo.py                  # new
├── test_tutor_models.py               # new
├── test_grading_privacy.py            # new
├── test_document_text.py              # new
├── test_gemini_client.py              # new
├── test_lesson_materials.py           # new
├── test_ai_tutor.py                   # new
├── test_tutor_drafts.py               # new
└── test_lesson_closing.py             # new
scripts/tutor_load_test.py             # new
smartclass/settings.py                 # edit: tutor settings, safe production defaults
requirements.in                        # new: direct dependencies, with pypdfium2
requirements.txt                       # edit: exact versions
Dockerfile, docker-compose.yml         # edit: threads, required secret, debug setting
.dockerignore                          # new
docs/*.md, README.md                   # edit at the end
```

**Structure Decision**: Stay in the single `classroom` app. New views go in their own file because
`views.py` already has more than 2,200 lines.

## Verification Plan

| Requirements | Built in | Main tests |
|---|---|---|
| FR-001 to FR-005 | `DocumentTextExtractor`, `LessonMaterialService`, lecturer card | Types, limits, scans, corrupt files, ownership, exact download, warning shown, Hebrew PDF |
| FR-006 to FR-013 | `TutorService`, student tab | Access, open lesson only, all files used, false references removed, not covered, follow-up, language rule, AI label |
| FR-014, FR-015 | `TutorDailyUsage`, `GeminiClient` | Limit under simultaneous use, message returned on failure, repeated request, time limit |
| FR-016 to FR-018 | Drafts in `TutorService` | Nothing posted before approval, exact text, posted once, anonymity option |
| FR-019, FR-020 | `LessonClosingService` | Counts, fewer than 3 hidden, names and quotes dropped, owner only |
| FR-021 to FR-025 | `TutorService`, cookies | No name or ID in any AI request, other browser, identity change, notice, delete, hidden instructions |
| FR-026, FR-027 | `LessonClosingService` | Chats gone at once, answer during closing discarded, AI failure, reopening |

SC-002 to SC-006 and SC-010 are measured as described in [quickstart.md](quickstart.md).

## Build Order

Each step must pass its tests before the next begins.

1. **Foundation**: `.dockerignore`, locked versions, safe production settings, cookie-only identity, shared
   Gemini client with time limits, neutral labels in grading, demo data.
2. **Story 1**: file reading and lesson materials.
3. **Story 2**: tutor, daily limit, student tab, server threads, and deleting chats
   when the lesson closes. This is the first complete version.
4. **Story 3**: draft and approve a question.
5. **Story 4**: summary at closing.
6. **Finish**: load test, evaluation with real slides, phone and desktop check, `docs/` and `README.md`.

## Risks

| Risk | Response |
|---|---|
| Mixed Hebrew and English lines in PDFs are reordered | Test real slides early; suggest PowerPoint when results are poor |
| Free Gemini limits block a full class | Use a paid project and check its limits before the demo |
| Cloud Run slows background work | Use instance-based billing, or accept a failed summary |
| Cookie-only identity breaks an existing page | Change it first, on its own, with the full test suite |
| Students share an ID | Known limitation until a real login exists |

## Outside This Feature

Two gaps in homework grading remain and need a separate small fix: grades are published without
approval, and an old grade survives a resubmission. Until fixed, they are known limitations. Sending
names and IDs to Gemini during grading is fixed in this feature, because Principle III allows no
exceptions.

## Complexity Tracking

No constitution exceptions.
