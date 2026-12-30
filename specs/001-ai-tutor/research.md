# Research: AI Tutor

**Date**: 2026-12-30 | **Feature**: [spec.md](spec.md)

"Checked" means it was tried in the project's Docker image or read in the provider's documentation on
this date.

## 1. How the tutor gets the lesson's content

- **Decision**: Send the text of all the lesson's files with every question, labelled by file and page.
  Limit each lesson to 5 files and 120,000 characters of text in total.
- **Rationale**: One lesson fits easily. The default model accepts 1,048,576 input tokens (checked).
  The tutor sees everything, so nothing relevant can be missed by a search step. Text that stays the
  same goes first in the prompt, because Gemini then charges less for repeated beginnings (implicit
  caching, checked).
- **Cost**: at $0.30 per million input tokens and $2.50 per million output tokens (checked), a question
  on a full-size lesson of about 50,000 tokens costs roughly $0.02 before any caching discount.
- **Alternatives considered**: Search with embeddings (RAG) adds a vector database for no benefit at
  this size. Sending the original files every time is slower and does not work the same way for both
  file types.

## 2. Reading PDF and PowerPoint text

- **Decision**: Keep `python-pptx` for PowerPoint. Read PDFs with `pypdfium2`, a new dependency. Put
  reading in one shared class, used by both lessons and homework.
- **Rationale**: In a test with a Hebrew PDF, the current reader (`pypdf`) returned the words of each
  Hebrew line in reverse order. `pypdfium2` returned them correctly (checked). It adds about 9 MB and
  has a permissive license.
- **Known limit**: A line that mixes Hebrew and English still came out with its parts reordered in both
  readers. The words themselves are intact. Real course slides must be part of the evaluation.
- **Alternatives considered**: `pypdf` layout mode reversed the letters as well. Reversing the text in
  our own code would break lines that are already correct.
- **Missing text**: The current code hides reading errors and returns empty text. The new class raises
  a clear error, and the lecturer is told which pages have no readable text.

## 3. Closing a lesson without waiting for the AI

- **Decision**: In one database transaction, close the lesson, copy the chat text into memory and
  delete all chats. Then create the summary in a background thread from the copy in memory.
- **Rationale**: Deletion is immediate and does not depend on the AI, so chats can never be left behind.
  If the server stops during the summary, only the summary is lost, which matches the owner's
  decision. No new service is needed.
- **Production note**: On Cloud Run, work after a response needs instance-based billing (checked in
  Google's documentation). With request-based billing, the summary may be slow or fail. A summary
  still pending after 5 minutes is shown as failed.
- **Alternatives considered**: Celery or a separate worker needs more containers. Keeping chats until
  the summary finishes needs a cleanup job and risks leaving them behind.

## 4. Keeping check-in fast while the tutor answers

- **Decision**: Run Gunicorn with 2 processes of 40 threads. Allow at most 32 tutor answers at once in
  each process. When all are busy, reply quickly with "busy, try again" and do not count the message.
- **Rationale**: Today only 3 requests run at once, so 3 waiting AI answers would block the whole class.
  Threads spend this time waiting, so they are cheap. Each process can answer a
  class of 30 alone and keeps 8 threads for check-in and polls. PostgreSQL's default of 100 connections
  covers the 80 threads. A smaller production database may need fewer.
- **Alternatives considered**: Async Django would mean rewriting much of the app. More processes would
  each load the image-recognition model into memory.
- **Measured**: SC-010 is met. The first setup, 3 processes of 16 threads with 12 answers each, told 5
  to 15 of 30 students "busy", because processes do not share requests evenly ([evaluation](evaluation.md)).

## 5. Time limits and backup models

- **Decision**: Move the existing backup-model logic into a shared `GeminiClient` that accepts a total
  time limit. Every AI call gets a limit: tutor answers 25
  seconds in total and 12 per attempt, the closing summary 60 seconds for both tries, and lecture summaries
  and grading 240 seconds in total.
- **Rationale**: The library supports a time limit per request (checked). Today there is no limit, and
  the retries can add up. One shared class avoids copying the logic.
- **To verify**: that the service accepts a 12-second limit, in the optional live test.

## 6. Correct references and honest answers

- **Decision**: Ask Gemini for a structured reply with the answer, its kind (lesson, not covered or
  conversation) and a list of file and page numbers. Code removes any reference that does not exist.
  If a lesson answer has no valid reference left, retry once, then show an error.
- **Rationale**: Numbers can be checked in code, while references inside free text cannot. This makes
  FR-008 a guarantee, not only an instruction.
- **Safety**: The tutor has no tools and cannot act. Materials and messages are marked as data in the
  prompt. The page shows replies as plain text, so they cannot run code.

## 7. Keeping a chat private to one browser

- **Decision**: Store a random key in a signed, HTTP-only cookie and only its hash in the database. A
  chat opens only when the lesson, student and browser key all match. Changing identity deletes the key.
- **Rationale**: The existing student cookie proves only that an ID was typed. Deleting the key on an
  identity change protects chats on a shared computer.

## 8. Student identity in existing pages

- **Decision**: Change `_get_student_id_from_request` to read only the signed cookie, and update the
  pages and tests that send an ID.
- **Rationale**: Required by the constitution and by the spec's dependency. The identification forms
  and check-in stay as they are, because they create the cookie.
- **Impact**: The page scripts already identify the student first. Many existing tests send an ID
  directly and need a small login helper.

## 9. Anonymous summary

- **Decision**: Send only student messages, labelled S1, S2 and so on, with the pages used. Gemini
  returns topics with labels and pages. Code counts the different students, removes topics with fewer
  than 3, checks the pages, and drops any topic that contains a participant's name, an ID or 6 or more
  words in a row from a message.
- **Rationale**: Counting and hiding are done by code, so FR-020 does not depend on the AI following
  instructions.

## 10. Gemini account

- **Decision**: Use a paid Gemini project whenever real students use the tutor.
- **Rationale**: Google's terms say human reviewers may read what is sent through unpaid services, and
  not to send personal information there (checked). Free limits on requests per minute may also be too
  low for a class. Limits apply to the whole project, so the real values must be checked in the account.
- **For the report**: Google still logs paid requests for a limited time.
