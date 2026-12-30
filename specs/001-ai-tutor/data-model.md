# Data Model: AI Tutor

All new models go in `classroom/models.py`, in one migration. "Lesson" is the existing `LectureSession`.

```text
LectureSession 1 ── * LessonMaterial
LectureSession 1 ── * TutorConversation 1 ── * TutorMessage
LectureSession 1 ── * ConfusionSummary
TutorDailyUsage   (one row per student per day, not linked to a lesson)
```

Deleting a lesson deletes everything linked to it.

## LessonMaterial

| Field | Type | Rules |
|---|---|---|
| `session` | link to lesson | required |
| `name` | text, 255 | file name without folders |
| `content_type` | text, 128 | set from the file extension, not from the browser |
| `size` | number | up to 20 MB |
| `data` | binary | the file exactly as uploaded; not loaded in lists |
| `pages` | JSON | `[{"number": 3, "text": "..."}]`, only pages with text |
| `page_count` | number | all pages, including those without text |
| `text_length` | number | used for the lesson's total limit |
| `uploaded_at` | date and time | automatic |

- Types: `.pdf` and `.pptx`. At least one page must have text.
- Limits per lesson: 5 files and 120,000 characters. The lesson is locked while checking, so two
  uploads at once cannot pass the limit.

## TutorConversation

| Field | Type | Rules |
|---|---|---|
| `session` | link to lesson | required |
| `student_id` | text, 32 | from the signed cookie; never sent to the AI |
| `browser_key_hash` | text, 64 | SHA-256 of the browser's random key |
| `pending_request_id` | UUID, empty allowed | the message being answered now |
| `pending_since` | date and time, empty allowed | expires after 60 seconds |
| `draft_id` | UUID, empty allowed | the one draft that may be approved |
| `created_at` | date and time | automatic |

- Unique: `session` + `student_id` + `browser_key_hash`.
- Exists only while the lesson is open.
- The draft text is not stored. Only its ID is, so it can be approved once.

## TutorMessage

| Field | Type | Rules |
|---|---|---|
| `conversation` | link | required |
| `role` | `STUDENT` or `TUTOR` | required |
| `request_id` | UUID | shared by a question and its answer |
| `body` | text | student messages: 1 to 2,000 characters |
| `kind` | `LESSON`, `NOT_COVERED`, `CONVERSATION` | tutor messages only; see [AI contract](contracts/ai-output.md) |
| `references` | JSON | `[{"material_id": 7, "file": "week5.pptx", "page": 12, "label": "Slide 12"}]` |
| `created_at` | date and time | automatic |

- Unique: `conversation` + `request_id` + `role`, which prevents double answers.
- A question and its answer are saved together, only after a successful answer.

## TutorDailyUsage

| Field | Type | Rules |
|---|---|---|
| `student_id` | text, 32 | required |
| `day` | date | Israel time |
| `count` | number | 0 up to the daily limit |

- Unique: `student_id` + `day`. It holds no message text and is kept when chats are deleted.
- If the server stops during an answer, the reserved message is returned when the pending request
  expires: at the student's next visit or message, or when the lesson closes.
- One message is reserved before calling the AI and returned if the call fails. Both steps are single
  database updates, so messages sent together cannot pass the limit.

## ConfusionSummary

| Field | Type | Rules |
|---|---|---|
| `session` | link to lesson | required |
| `status` | `PENDING`, `READY`, `NOT_ENOUGH`, `FAILED` | see below |
| `topics` | JSON | `[{"title": "...", "student_count": 5, "pages": [{"file": "week5.pptx", "label": "Slide 12"}]}]` |
| `created_at` | date and time | when the lesson closed |
| `finished_at` | date and time, empty allowed | |

- One row for each closing of a lesson that has files or tutor messages, even when nobody used the
  tutor.
- `NOT_ENOUGH`: no topic was raised by at least 3 different students. When fewer than 3 students sent
  messages, it is set at once without calling the AI.
- A row still `PENDING` after 5 minutes is shown as `FAILED`.

## Lifecycle

```text
Lesson closed ──open──► Lesson open ──close──► Lesson closed
                         chats allowed          same moment: chats and drafts deleted
                                                then: PENDING ─► READY / NOT_ENOUGH / FAILED
```

- Opening a lesson also deletes any leftover chats, in case its status was changed another way.
- An answer that arrives after closing finds no conversation, so it is discarded.
- Tutor models are not added to the Django admin, so chats cannot be read there.

## Settings

| Name | Default |
|---|---|
| `TUTOR_DAILY_LIMIT` | 30 |
| `TUTOR_MAX_MESSAGE_CHARS` | 2,000 |
| `TUTOR_HISTORY_MESSAGES` | 10 |
| `TUTOR_ANSWER_DEADLINE_SECONDS` | 25 in total |
| `TUTOR_ATTEMPT_TIMEOUT_SECONDS` | 12 |
| `CONFUSION_SUMMARY_DEADLINE_SECONDS` | 60 for both tries together |
| `GEMINI_LONG_DEADLINE_SECONDS` | 240 in total, for lecture summaries and grading |
| `GEMINI_LONG_ATTEMPT_TIMEOUT_SECONDS` | 120 |
| `TUTOR_MAX_PARALLEL_ANSWERS` | 32 per process |
| `LESSON_MAX_FILES` | 5 |
| `LESSON_MAX_TEXT_CHARS` | 120,000 |
| `CONFUSION_MIN_STUDENTS` | 3 |
