# Evaluation: AI Tutor

**Date**: 2026-12-31 | **Feature**: [spec.md](spec.md)

Only measured results are written here. A section marked "Not done yet" has no results.

## Load test (SC-010)

SC-010: while 30 students use the tutor at the same time, check-in and polls still respond within
2 seconds.

**Result**: met in this local test, in 3 of 3 runs, and all 30 students got a tutor answer. The first
server setup also met it, but told 5 to 15 of the 30 students that the tutor is busy, so it was changed.

### Setup

- **Script**: [`scripts/tutor_load_test.py`](../../scripts/tutor_load_test.py). The commands to run it
  are at the top of the file.
- **Server**: the Gunicorn command of the `Dockerfile` (`gthread`, 2 processes of 40 threads), with
  `DEBUG` off, at most 32 tutor answers at once per process, and PostgreSQL 16 starting empty.
- **AI**: a fake that waits 10 seconds. No request reached Gemini, so this says nothing about real
  answer times or answer quality.
- **Scenario**: 30 rostered students, one live lesson with one file and one active poll. Each student
  has their own cookies. All 30 ask the tutor at the same moment. While the answers are pending, each
  polls the live state every 2 seconds, all 30 check in at once (with the current PIN or QR token) and
  then all 30 vote at once. The same is then repeated without the tutor (baseline).
- **Machine**: a laptop (Apple M4, 10 cores, 16 GB) with Docker Desktop 29.10.2. The server and the
  simulated students ran in the same container, the database in another one, and other containers were
  running on the laptop. This is not Cloud Run, and there was no real network between the students and
  the server.

### Check-in and polls

Times are in seconds. Each row covers one of the 3 runs. No request failed and none took over 2 seconds.

| Run | Action | Requests | With tutor: median / p95 / max | Baseline: median / p95 / max |
|---|---|---|---|---|
| 1 | Check-in | 30 | 0.053 / 0.061 / 0.068 | 0.040 / 0.055 / 0.057 |
| 1 | Poll vote | 30 | 0.075 / 0.086 / 0.089 | 0.063 / 0.082 / 0.083 |
| 1 | Live state | 150 | 0.016 / 0.021 / 0.081 | 0.018 / 0.020 / 0.083 |
| 2 | Check-in | 30 | 0.063 / 0.077 / 0.081 | 0.051 / 0.073 / 0.074 |
| 2 | Poll vote | 30 | 0.051 / 0.061 / 0.065 | 0.061 / 0.069 / 0.073 |
| 2 | Live state | 150 | 0.017 / 0.020 / 0.077 | 0.016 / 0.019 / 0.062 |
| 3 | Check-in | 30 | 0.046 / 0.067 / 0.068 | 0.046 / 0.055 / 0.062 |
| 3 | Poll vote | 30 | 0.070 / 0.083 / 0.084 | 0.064 / 0.075 / 0.076 |
| 3 | Live state | 150 | 0.017 / 0.020 / 0.080 | 0.017 / 0.019 / 0.056 |

### Tutor questions

| Run | Answered | Told "busy" | Answer time: median / max | Answered per process |
|---|---|---|---|---|
| 1 | 30 of 30 | 0 | 10.16 / 10.18 | 28, 2 |
| 2 | 30 of 30 | 0 | 10.16 / 10.19 | 30, 0 |
| 3 | 30 of 30 | 0 | 10.17 / 10.19 | 28, 2 |

### Why the server setup changed

The limit applies to each process separately, and the processes do not share requests evenly. With many
small processes, one can be full while another is free. Each setup was run 3 times.

| Processes x threads | Limit per process | Answered | Check-in max | Vote max | Live state max | SC-010 |
|---|---|---|---|---|---|---|
| 3 x 16 (first setup) | 12 | 15 to 25 | 0.06 | 0.10 | 0.06 | met, 3 of 3 |
| 3 x 16 | 16 | 30 | 9.24 | 6.35 | 10.03 | not met, 0 of 3 |
| 3 x 16 | 20 | 30 | 9.21 | 6.36 | 9.97 | not met, 0 of 3 |
| **2 x 40 (current)** | **32** | **30** | **0.08** | **0.09** | **0.08** | **met, 3 of 3** |

The limit must stay below the number of threads. Otherwise waiting answers take every thread of a process
and check-in waits with them. Now one process can answer all 30 students and still has 8 free threads.
More than 32 students asking within the same few seconds can still get a "busy" reply.

## Answer quality on real course slides (SC-002 to SC-005)

**Not done yet.** Needs real course slides and a person who knows the subject.

Ask at least 20 questions, at least 5 of them not covered by the files, with the real AI. Write "yes" or
"no" in the judgement columns and "-" where a column does not apply.

**Files used**: | **Model**: | **Judged by**: | **Date**:

| # | Question | Covered? | Answer time (s) | Correct? | Every reference exists? | Reference relevant? | Says it is not covered? | Notes |
|---|---|---|---|---|---|---|---|---|
| 1 |  |  |  |  |  |  |  |  |
| 2 |  |  |  |  |  |  |  |  |
| 3 |  |  |  |  |  |  |  |  |
| 4 |  |  |  |  |  |  |  |  |
| 5 |  |  |  |  |  |  |  |  |
| 6 |  |  |  |  |  |  |  |  |
| 7 |  |  |  |  |  |  |  |  |
| 8 |  |  |  |  |  |  |  |  |
| 9 |  |  |  |  |  |  |  |  |
| 10 |  |  |  |  |  |  |  |  |
| 11 |  |  |  |  |  |  |  |  |
| 12 |  |  |  |  |  |  |  |  |
| 13 |  |  |  |  |  |  |  |  |
| 14 |  |  |  |  |  |  |  |  |
| 15 |  |  |  |  |  |  |  |  |
| 16 |  |  |  |  |  |  |  |  |
| 17 |  |  |  |  |  |  |  |  |
| 18 |  |  |  |  |  |  |  |  |
| 19 |  |  |  |  |  |  |  |  |
| 20 |  |  |  |  |  |  |  |  |

| Criterion | Target | Result |
|---|---|---|
| SC-002: answers within 15 seconds | at least 90% |  |
| SC-003: covered questions answered correctly | at least 85% |  |
| SC-004: references that exist | 100% |  |
| SC-004: answers with a relevant reference | at least 90% |  |
| SC-005: uncovered questions reported as not covered | at least 90% |  |

## Student trial (SC-001, SC-006)

**Not done yet.** Needs at least 5 students.

1. Upload real files to a lesson and start it.
2. Each student opens the lesson on their own phone or computer, with no explanation of the tutor.
3. Time from entering the open lesson until the first question is sent.
4. The student uses the tutor for a few minutes on something they did not understand.
5. The student rates "this helped me understand" from 1 (not at all) to 5 (very much).

Do not write student names or IDs here.

**Date**: | **Lesson**:

| Student | Seconds to first question | Rating (1 to 5) | Comment |
|---|---|---|---|
| S1 |  |  |  |
| S2 |  |  |  |
| S3 |  |  |  |
| S4 |  |  |  |
| S5 |  |  |  |

| Criterion | Target | Result |
|---|---|---|
| SC-001: time to the first question | under 30 seconds |  |
| SC-006: average rating | at least 4 out of 5 |  |

## Final checks

| Check | Result (2026-12-31) |
|---|---|
| Full test suite in Docker | 261 passed, 5 skipped (the optional live Gemini tests), inside the clean image |
| Missing-migration check | no changes detected |
| Clean build in Docker | built without cache; no `.env` in the image; starts in production mode and reports healthy |
| Live Gemini tests of the tutor | passed: a covered question was answered from the right slide (5.5 s), an uncovered one was refused (3.4 s), and 3 students' messages in two languages became one topic (2.5 s) |
| Manual checks in [quickstart.md](quickstart.md) | behaved as expected, see below |

The manual checks used the demo slides and a small Hebrew test PDF, not real course slides. The chat,
the drafted question and the lecturer's summary were checked at phone and desktop size; uploads and the
missing-key check only at desktop size. The second browser
was simulated with a separate cookie store. Real answers took about 1 to 4 seconds in these few tries,
which is too few to judge SC-002.

Found during the checks:

- Without a Gemini key, students saw a technical message. Fixed: they now read that the tutor could not
  answer and the message was not counted.
- Once, the AI put a wrong letter inside a Hebrew word of a drafted question. The student can edit the
  draft before posting. Hebrew quality should be judged in the test on real slides.
