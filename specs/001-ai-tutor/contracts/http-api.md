# Contract: HTTP API

All paths start with `/api/v1/sessions/<code>/`. Errors use the existing RFC 9457 format.

- **Student** means a student with access to the lesson, identified only by the signed cookie.
- **Lecturer** means the signed-in owner of the course.
- Every new endpoint that changes data uses Django's CSRF protection.

| Method and path | Who | Purpose |
|---|---|---|
| `GET materials/` | Student, lecturer | List files |
| `POST materials/` | Lecturer | Upload one file (`file`) |
| `DELETE materials/<id>/` | Lecturer | Remove a file |
| `GET materials/<id>/download/` | Student, lecturer | Get the original file |
| `GET tutor/` | Student | Load this browser's chat |
| `DELETE tutor/` | Student | Delete this browser's chat |
| `POST tutor/messages/` | Student | Ask a question |
| `POST tutor/draft/` | Student | Draft a question for the lecturer |
| `POST tutor/draft/approve/` | Student | Post the approved text to Q&A |
| `GET confusion-summaries/` | Lecturer | List summaries, newest first |

## Materials

`GET materials/` returns:

```json
{"materials": [{"id": 7, "name": "week5.pptx", "size": 482113, "page_count": 24,
                "download_url": "/api/v1/...", "pages_without_text": [9]}]}
```

`pages_without_text` is included only for the lecturer. `POST` returns `201` with one such object.

## Tutor

`GET tutor/` returns:

```json
{"available": true, "reason": null, "remaining_today": 27, "answer_in_progress": false,
 "messages": [{"role": "TUTOR", "body": "...", "kind": "LESSON",
               "references": [{"material_id": 7, "file": "week5.pptx", "label": "Slide 12"}]}]}
```

`reason` is `LESSON_CLOSED` or `NO_MATERIALS` when `available` is false. `answer_in_progress` is true
while a message is being answered. A student's own message has `kind` null and no references.
`DELETE` returns `204`.

`POST tutor/messages/` takes `{"request_id": "<uuid>", "body": "..."}` and returns `201` with the
tutor's message and `remaining_today`. Sending a finished `request_id` again returns the saved answer
with `200` and does not count again. The message fields and `remaining_today` are at the top level.
A chat deleted while its answer was being prepared gives `409 CONFLICT`.

`POST tutor/draft/` takes `{"request_id": "<uuid>"}` and returns `201` with `{"draft_id": "<uuid>",
"body": "...", "remaining_today": 26}`. It needs at least one message in the chat (`422` otherwise) and
counts as one message. It shares the one-at-a-time rule of messages. The draft text is not stored, so a
repeated `request_id` is not replayed: it makes a new draft, which counts again.

`POST tutor/draft/approve/` takes `{"draft_id": "<uuid>", "body": "<approved text>",
"is_anonymous_to_peers": true, "student_name": "..."}` and returns `201` with `{"id": <Q&A comment ID>}`.
The name, the text rules (not empty, no length limit) and the live/offline mode are those of the existing
Q&A endpoint. It does not count as a message. A draft works once. A new draft replaces the previous one.
In a closed lesson it gives `409 TUTOR_LESSON_CLOSED`. Cancelling needs no request.

## Lecturer summary

```json
{"summaries": [{"status": "READY", "created_at": "2026-12-30T12:00:00Z",
  "topics": [{"title": "Polymorphism", "student_count": 5,
              "pages": [{"file": "week5.pptx", "label": "Slide 12"}]}]}]}
```

## Changes to existing endpoints

- `live-state/` gains one small field, `tutor_available` (true or false).
- Student endpoints ignore `student_id` and `author_id` in the request and use only the signed cookie.
  `identify/`, `checkin/` and the identification forms still accept an ID.
- Closing a lesson in the lecturer page also deletes its chats and starts the summary.

## Errors

| Status | Code | When |
|---|---|---|
| 403 | `FORBIDDEN` | No access, or no identity cookie |
| 404 | `NOT_FOUND` | The lesson or file does not exist |
| 409 | `TUTOR_LESSON_CLOSED` | The lesson is not open, or closed during the answer |
| 409 | `TUTOR_NO_MATERIALS` | The lesson has no files |
| 409 | `TUTOR_ANSWER_IN_PROGRESS` | The previous message is still being answered |
| 409 | `TUTOR_DRAFT_NOT_AVAILABLE` | The draft was already used or replaced |
| 422 | `VALIDATION_ERROR` | Bad file, or an empty or too long message |
| 429 | `TUTOR_DAILY_LIMIT` | The daily limit is reached |
| 503 | `TUTOR_BUSY` | Too many answers at once |
| 503 | `GEMINI_UNAVAILABLE` | The AI failed or took too long |

Failed messages are never counted.
