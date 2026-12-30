"""Load test for SC-010: check-in and polls stay fast while 30 students use the tutor.

The script creates a course with 30 rostered students, one live lesson with a file and an
active poll, and starts the real gunicorn server with the worker settings of the Dockerfile
and DEBUG off. The AI is a fake that waits 10 seconds: it is patched in by a small WSGI
module that this script writes to a temporary folder, so it exists only in this test.
No request reaches Gemini.

Phase 1: all 30 students ask the tutor at the same moment. While those answers are pending,
every student polls the live state every 2 seconds, all 30 check in at once (with the current
rotating PIN or QR token) and then all 30 vote at once.
Phase 2: the same check-ins, votes and polling without the tutor (baseline).

Run it only against an empty, throwaway PostgreSQL: it refuses a database that has courses.
From the repository root:

    docker build -t smartclass-devtest .
    docker network create sct-load-net
    docker run -d --name sct-load-db --network sct-load-net \\
        --tmpfs /var/lib/postgresql/data -e POSTGRES_DB=smartclass \\
        -e POSTGRES_USER=smartclass -e POSTGRES_PASSWORD=smartclass postgres:16
    docker run --rm --name sct-load-web --network sct-load-net -v "$PWD":/app:ro \\
        -e DATABASE_URL=postgres://smartclass:smartclass@sct-load-db:5432/smartclass \\
        smartclass-devtest python scripts/tutor_load_test.py
    docker rm -f sct-load-db
    docker network rm sct-load-net

Start a new database for every run. To try another limit of parallel answers per server
process, add for example `-e TUTOR_MAX_PARALLEL_ANSWERS=16` to the second `docker run`.

Exit code: 0 if every check-in, vote and live-state request succeeded within 2 seconds;
1 if any of them was slower or failed; 2 if the test itself could not run or is not valid.
"""

import collections
import io
import json
import math
import os
import pathlib
import re
import secrets
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import uuid

import httpx

ROOT = pathlib.Path(__file__).resolve().parent.parent
STUDENTS = 30
AI_WAIT_SECONDS = 10
LIMIT_SECONDS = 2.0
POLL_EVERY_SECONDS = 2.0
POLLS_PER_STUDENT = 5
CHECKIN_AT_SECONDS = 1.0
VOTE_AT_SECONDS = 4.0
PORT = 8765
BASE_URL = f"http://127.0.0.1:{PORT}"
SESSION_CODE = "LOAD30"

# The only place where the fake AI exists. gunicorn imports it instead of smartclass.wsgi.
FAKE_WSGI = """\
import json, os, time, types

from smartclass.wsgi import application
from classroom.services.gemini_client import GeminiClient


def _generate_content(model, contents, config):
    with open(os.environ["LOAD_TEST_CALLS"], "a") as log:
        log.write(f"{os.getpid()}\\n")
    time.sleep(float(os.environ["LOAD_TEST_AI_WAIT"]))
    return types.SimpleNamespace(text=json.dumps({
        "answer": "An object keeps its data together with its methods.",
        "kind": "LESSON",
        "references": [{"file_number": 1, "page_number": 1}],
    }))


_fake = types.SimpleNamespace(models=types.SimpleNamespace(generate_content=_generate_content))
GeminiClient.get_client = staticmethod(lambda: _fake)
"""


class InvalidRun(Exception):
    pass


def setup_django():
    os.environ["DEBUG"] = "False"
    os.environ["GEMINI_API_KEY"] = ""
    os.environ["SECRET_KEY"] = secrets.token_urlsafe(48)
    os.environ["ALLOWED_HOSTS"] = "127.0.0.1"
    os.environ["DJANGO_SETTINGS_MODULE"] = "smartclass.settings"
    sys.path.insert(0, str(ROOT))
    import django

    django.setup()


def prepare_database():
    """Refuse a used database, then migrate the empty one."""
    from django.core.management import call_command
    from django.db import OperationalError, connection

    deadline = time.monotonic() + 30
    while True:
        try:
            connection.ensure_connection()
            break
        except OperationalError:
            if time.monotonic() > deadline:
                raise InvalidRun("The database did not answer within 30 seconds.")
            time.sleep(0.5)

    from classroom.models import Course

    if Course._meta.db_table in connection.introspection.table_names() and Course.objects.exists():
        raise InvalidRun("This database already has courses. Use an empty, throwaway database.")
    call_command("migrate", interactive=False, verbosity=0)


def israeli_id(number: int) -> str:
    body = f"{30000000 + number:08d}"
    total = sum(sum(divmod(int(ch) * (1 + i % 2), 10)) for i, ch in enumerate(body))
    return body + str(-total % 10)


def create_lesson():
    from django.contrib.auth import get_user_model
    from django.core.files.base import ContentFile

    from classroom.management.commands.seed_demo import _sample_pptx
    from classroom.models import Course, CourseRosterEntry, LectureSession
    from classroom.services import ClassroomInteractionService, LessonMaterialService

    lecturer = get_user_model().objects.create_user(username="load_lecturer")
    course = Course.objects.create(
        lecturer=lecturer, code="LOAD101", title="Load test", semester="2026-A"
    )
    students = [(israeli_id(n), f"Student Number{chr(65 + n % 26)}") for n in range(STUDENTS)]
    for student_id, name in students:
        CourseRosterEntry.objects.create(course=course, student_id=student_id, full_name=name)
    session = LectureSession.objects.create(
        course=course, session_code=SESSION_CODE, title="Load test lesson"
    )
    LessonMaterialService.add(session, ContentFile(_sample_pptx(), name="oop-basics.pptx"))
    poll = ClassroomInteractionService.launch_poll(session=session, preset_type="UNDERSTANDING")
    return session, poll, students


def reset_attendance_and_votes(session, poll):
    from classroom.models import AttendanceRecord, PollVote

    AttendanceRecord.objects.filter(session=session).delete()
    PollVote.objects.filter(poll=poll).delete()
    poll.options.update(vote_count=0)


def server_command(wsgi_module: str) -> list[str]:
    """The Dockerfile's gunicorn command, with only the application and address replaced."""
    dockerfile = (ROOT / "Dockerfile").read_text()
    match = re.search(r'exec (gunicorn smartclass\.wsgi:application [^"]*)"', dockerfile)
    if not match:
        raise InvalidRun("No gunicorn command found in the Dockerfile.")
    command = shlex.split(match.group(1))
    command[1] = f"{wsgi_module}:application"
    command[command.index("--bind") + 1] = f"127.0.0.1:{PORT}"
    return command


class Student:
    """One browser: its own connections and its own cookies."""

    def __init__(self, student_id, name):
        self.student_id = student_id
        self.name = name
        self.cookies = {}
        # Idle connections are dropped before gunicorn's 2-second keep-alive closes them.
        self.http = httpx.Client(
            base_url=BASE_URL,
            trust_env=False,
            timeout=40,
            limits=httpx.Limits(keepalive_expiry=1.5),
        )

    def request(self, method, path, payload=None, csrf=False):
        # Cookies are kept by hand: with DEBUG off some are Secure, and this is plain HTTP.
        headers = {"Cookie": "; ".join(f"{k}={v}" for k, v in self.cookies.items())}
        if csrf:
            headers["X-CSRFToken"] = self.cookies["csrftoken"]
        response = self.http.request(method, path, json=payload, headers=headers)
        for header in response.headers.get_list("set-cookie"):
            key, _, value = header.split(";", 1)[0].partition("=")
            self.cookies[key] = value
        return response

    def enter_lesson(self):
        api = f"/api/v1/sessions/{SESSION_CODE}"
        for response in (
            self.request("GET", f"/s/{SESSION_CODE}/"),
            self.request(
                "POST",
                f"{api}/identify/",
                {"student_id": self.student_id, "student_name": self.name},
            ),
            self.request("GET", f"{api}/tutor/"),
        ):
            if response.status_code != 200:
                raise InvalidRun(f"Setup request failed with status {response.status_code}.")


class Recorder:
    def __init__(self):
        self.rows = []  # (action, started, seconds, outcome, ok)
        self.lock = threading.Lock()

    def measure(self, action, send, check):
        started = time.monotonic()
        try:
            response = send()
            seconds = time.monotonic() - started
            ok, outcome = check(response)
        except Exception as exc:
            seconds = time.monotonic() - started
            ok, outcome = False, type(exc).__name__
        with self.lock:
            self.rows.append((action, started, seconds, outcome, ok))

    def of(self, action):
        return [row for row in self.rows if row[0] == action]


def expect(status, condition=lambda data: True):
    def check(response):
        ok = response.status_code == status and condition(response.json())
        outcome = str(response.status_code)
        if not ok:
            outcome += " " + response.text[:120]
        return ok, outcome

    return check


def tutor_outcome(response):
    """An answer and a polite "busy" are both expected; anything else is not."""
    code = "" if response.status_code == 201 else response.json().get("error_code", "")
    outcome = f"{response.status_code} {code}".strip()
    return outcome in ("201", "503 TUTOR_BUSY"), outcome


def run_phase(students, session, poll, with_tutor):
    from classroom.services.attendance_token import AttendanceTokenService

    recorder = Recorder()
    api = f"/api/v1/sessions/{SESSION_CODE}"
    option_ids = list(poll.options.values_list("id", flat=True))
    start = time.monotonic() + 0.5

    def wait_until(offset):
        time.sleep(max(0.0, start + offset - time.monotonic()))

    def ask(student):
        wait_until(0)
        recorder.measure(
            "tutor",
            lambda: student.request(
                "POST",
                f"{api}/tutor/messages/",
                {"request_id": str(uuid.uuid4()), "body": "What is encapsulation?"},
                csrf=True,
            ),
            tutor_outcome,
        )

    def poll_live_state(index, student):
        offset = POLL_EVERY_SECONDS * index / STUDENTS
        for number in range(POLLS_PER_STUDENT):
            wait_until(offset + number * POLL_EVERY_SECONDS)
            recorder.measure(
                "live-state",
                lambda: student.request("GET", f"{api}/live-state/?portal=student"),
                expect(200, lambda data: data["student_access"]["allowed"]),
            )

    def check_in(index, student):
        wait_until(CHECKIN_AT_SECONDS)
        token, pin = AttendanceTokenService.generate_token_and_pin(session)
        recorder.measure(
            "check-in",
            lambda: student.request(
                "POST",
                f"{api}/checkin/",
                {
                    "student_id": student.student_id,
                    "student_name": student.name,
                    "token": pin if index % 2 else token,
                },
            ),
            expect(201),
        )

    def vote(index, student):
        wait_until(VOTE_AT_SECONDS)
        recorder.measure(
            "poll vote",
            lambda: student.request(
                "POST",
                f"/api/v1/polls/{poll.id}/vote/",
                {"option_id": option_ids[index % len(option_ids)]},
            ),
            expect(201),
        )

    threads = []
    for index, student in enumerate(students):
        threads.append(threading.Thread(target=poll_live_state, args=(index, student)))
        threads.append(threading.Thread(target=check_in, args=(index, student)))
        threads.append(threading.Thread(target=vote, args=(index, student)))
        if with_tutor:
            threads.append(threading.Thread(target=ask, args=(student,)))
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return recorder


def percentile(values, fraction):
    ordered = sorted(values)
    return ordered[max(0, math.ceil(fraction * len(ordered)) - 1)]


def report(title, recorder):
    print(f"\n{title}")
    print(f"{'action':<12}{'count':>6}{'median s':>10}{'p95 s':>8}{'max s':>8}{'failed':>8}{'> 2 s':>7}")
    passed = True
    for action in ("check-in", "poll vote", "live-state"):
        rows = recorder.of(action)
        times = [row[2] for row in rows]
        failed = [row for row in rows if not row[4]]
        slow = sum(t > LIMIT_SECONDS for t in times)
        passed = passed and not failed and not slow
        print(
            f"{action:<12}{len(rows):>6}{percentile(times, 0.5):>10.3f}"
            f"{percentile(times, 0.95):>8.3f}{max(times):>8.3f}{len(failed):>8}{slow:>7}"
        )
        for outcome, count in collections.Counter(row[3] for row in failed).items():
            print(f"    {count} x {outcome}")
    return passed


def report_tutor(recorder, calls_log):
    rows = recorder.of("tutor")
    print("\nTutor questions")
    for outcome, count in sorted(collections.Counter(row[3] for row in rows).items()):
        times = [row[2] for row in rows if row[3] == outcome]
        print(
            f"    {count} x {outcome}: median {percentile(times, 0.5):.3f} s, "
            f"p95 {percentile(times, 0.95):.3f} s, max {max(times):.3f} s"
        )
    per_process = collections.Counter(calls_log.read_text().split())
    print(f"    accepted per server process: {sorted(per_process.values(), reverse=True)}")

    answered = [row for row in rows if row[3] == "201"]
    if not answered or not all(row[4] for row in rows):
        raise InvalidRun("The tutor did not answer as expected, so the load was not real.")
    first_answer = min(row[1] + row[2] for row in answered)
    for action in ("check-in", "poll vote", "live-state"):
        during = sum(row[1] < first_answer for row in recorder.of(action))
        total = len(recorder.of(action))
        print(f"    {action} requests sent while answers were pending: {during} of {total}")
        if action != "live-state" and during != total:
            raise InvalidRun(f"Some {action} requests were sent after the tutor load ended.")


def main():
    began = time.monotonic()
    setup_django()
    prepare_database()
    session, poll, people = create_lesson()

    with tempfile.TemporaryDirectory() as temp:
        temp = pathlib.Path(temp)
        (temp / "load_test_wsgi.py").write_text(FAKE_WSGI)
        calls_log = temp / "ai_calls.log"
        calls_log.touch()
        command = server_command("load_test_wsgi")
        print("server:", shlex.join(command))
        print(
            "parallel tutor answers per process:",
            os.environ.get("TUTOR_MAX_PARALLEL_ANSWERS") or "default",
        )
        with open(temp / "gunicorn.log", "w+") as server_log:
            server = subprocess.Popen(
                command,
                cwd=ROOT,
                env={
                    **os.environ,
                    "PYTHONPATH": f"{temp}{os.pathsep}{ROOT}",
                    "LOAD_TEST_CALLS": str(calls_log),
                    "LOAD_TEST_AI_WAIT": str(AI_WAIT_SECONDS),
                },
                stdout=server_log,
                stderr=subprocess.STDOUT,
            )
            try:
                wait_for_server(server)
                students = [Student(student_id, name) for student_id, name in people]
                for student in students:
                    student.enter_lesson()

                loaded = run_phase(students, session, poll, with_tutor=True)
                passed = report("With 30 tutor questions pending", loaded)
                report_tutor(loaded, calls_log)

                reset_attendance_and_votes(session, poll)
                baseline = run_phase(students, session, poll, with_tutor=False)
                passed = report("Baseline, without the tutor", baseline) and passed
            finally:
                server.terminate()
                server.wait(timeout=30)
                server_log.seek(0)
                problems = [
                    line for line in server_log if re.search(r"ERROR|CRITICAL|Traceback", line)
                ]
                if problems:
                    print(f"\n{len(problems)} error lines in the server log, first ones:")
                    print("".join(problems[:10]))

    print(f"\ntotal time: {time.monotonic() - began:.1f} s")
    print(f"SC-010: {'PASS' if passed else 'FAIL'}")
    return 0 if passed else 1


def wait_for_server(server):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and server.poll() is None:
        try:
            httpx.get(f"{BASE_URL}/healthz/", trust_env=False, timeout=2)
            return
        except httpx.HTTPError:
            time.sleep(0.2)
    raise InvalidRun("The server did not start.")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except InvalidRun as error:
        print(f"Load test not run: {error}", file=sys.stderr)
        sys.exit(2)
