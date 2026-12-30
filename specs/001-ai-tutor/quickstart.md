# Quickstart: Check That the AI Tutor Works

See the [API contract](contracts/http-api.md) and [data model](data-model.md) for details.

## Before you start

- Docker is running. If port 8000 is busy, set another port with `WEB_PORT` in `.env`.
- `.env` contains `GEMINI_API_KEY`. `SECRET_KEY` is needed only when `DEBUG` is off. Use a paid Gemini project with real students.
- You have one real PowerPoint and one Hebrew PDF.

```bash
docker compose up --build -d
```

```bash
docker compose exec web python manage.py seed_demo
```

## Automated tests

```bash
docker compose exec web python -m pytest -q
```

Expected: all tests pass, and only the optional live Gemini tests are skipped.

## Manual checks

| # | Do this | Expect |
|---|---|---|
| 1 | As the lecturer, open a lesson and look at the upload area | The warning about student downloads is visible |
| 2 | Upload the PowerPoint, the PDF and a scanned PDF | Two are accepted; the scan is refused with a reason |
| 3 | Start the lesson, open it as a student and ask about one slide | A clear answer with the right file and slide |
| 4 | Write "explain it more simply", then ask in Hebrew | It continues the same topic; Hebrew reads right to left |
| 5 | Ask about something not in the files | It says so and offers to ask the lecturer |
| 6 | Choose "Ask the lecturer", edit, then approve | Only the edited text appears in Q&A, once |
| 7 | Open the lesson in another browser with the same student ID | The chat is empty |
| 8 | Ask about one topic as 3 different students, then end the lesson | Tutor disappears; the summary shows the topic with 3 students |
| 9 | Start the lesson again | Every student has an empty chat; the old summary is still there |
| 10 | Remove the Gemini key, restart, and ask | A clear error; typed text stays; the remaining count is unchanged |

Do checks 3 to 6 at phone size as well.

## Measuring success

- **SC-003 to SC-005**: prepare 20 or more questions on real slides, at least 5 of them not covered.
  Record whether each answer is correct, its reference is relevant, and it admits what is missing.
- **SC-002 and SC-010**: run the load test with 30 students and a fake AI that waits 10 seconds, and
  measure check-in and polls. Measure real answer times separately.
- **SC-006**: ask at least 5 students to rate "this helped me understand" from 1 to 5.
