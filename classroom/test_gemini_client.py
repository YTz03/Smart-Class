"""Tests for GeminiClient. Time is faked, so nothing waits and nothing is sent."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import pytest
from google.genai import types
from pydantic import BaseModel

from classroom.services import (
    GeminiAIService,
    GeminiClient,
    GeminiUnavailableError,
)

PRIMARY = "gemini-3.5-flash-lite"
MODELS = [PRIMARY, *GeminiClient.FALLBACK_MODELS]
BUSY = RuntimeError("503 UNAVAILABLE: high demand")
MISSING = RuntimeError("404 NOT_FOUND")
OK = SimpleNamespace(text='{"value": 7}')


class Out(BaseModel):
    value: int


class FakeClock:
    def __init__(self):
        self.now = 1000.0
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.fixture
def clock(settings):
    settings.GEMINI_MODEL = PRIMARY
    fake = FakeClock()
    with patch("classroom.services.gemini_client.time", fake):
        yield fake


def make_client(clock, *steps):
    """Each step is (seconds_spent, result_or_exception)."""
    remaining = list(steps)
    client = MagicMock()

    def call(**kwargs):
        spent, outcome = remaining.pop(0)
        clock.now += spent
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    client.models.generate_content.side_effect = call
    return client


def models_used(client):
    return [c.kwargs["model"] for c in client.models.generate_content.call_args_list]


def timeouts_used(client):
    return [
        c.kwargs["config"].http_options.timeout
        for c in client.models.generate_content.call_args_list
    ]


def run(client, total=100, attempt=12, config=None):
    return GeminiClient.generate(
        "hello",
        config or types.GenerateContentConfig(),
        total_seconds=total,
        attempt_seconds=attempt,
        client=client,
    )


def test_busy_retries_once_then_next_model(clock):
    client = make_client(clock, (0, BUSY), (0, BUSY), (0, BUSY), (0, OK))
    assert run(client) is OK
    assert models_used(client) == [MODELS[0], MODELS[0], MODELS[1], MODELS[1]]
    assert clock.sleeps == [1.5, 1.5]


def test_missing_model_moves_on_without_retry(clock):
    client = make_client(clock, (0, MISSING), (0, OK))
    assert run(client) is OK
    assert models_used(client) == MODELS[:2]
    assert clock.sleeps == []


def test_other_errors_are_raised_at_once(clock):
    client = make_client(clock, (0, ValueError("400 INVALID_ARGUMENT")))
    with pytest.raises(ValueError):
        run(client)
    assert len(models_used(client)) == 1


def test_all_models_busy_raises_last_error(clock):
    client = make_client(clock, *[(0, BUSY)] * 6)
    with pytest.raises(RuntimeError, match="UNAVAILABLE"):
        run(client)
    assert len(models_used(client)) == 6


@pytest.mark.parametrize(
    "error",
    [
        httpx.ReadTimeout("read"),
        RuntimeError("504 DEADLINE_EXCEEDED"),
        RuntimeError("The read operation timed out"),
    ],
)
def test_timeout_goes_to_next_model(clock, error):
    client = make_client(clock, (12, error), (0, OK))
    assert run(client, total=25) is OK
    assert models_used(client) == MODELS[:2]
    assert timeouts_used(client) == [12000, 12000]


def test_attempt_is_limited_by_remaining_time(clock):
    client = make_client(clock, (12, httpx.ReadTimeout("t")), (12, httpx.ReadTimeout("t")))
    with pytest.raises(GeminiUnavailableError, match="too long"):
        run(client, total=24.5)
    # 0.5 s is left after two attempts, so no third one starts.
    assert timeouts_used(client) == [12000, 12000]


def test_last_attempt_gets_only_what_is_left(clock):
    client = make_client(clock, (12, httpx.ReadTimeout("t")), (0, OK))
    run(client, total=20)
    assert timeouts_used(client) == [12000, 8000]
    headers = client.models.generate_content.call_args.kwargs["config"].http_options.headers
    # The API rejects server deadlines under 10 s; the local limit stays at 8 s.
    assert headers["X-Server-Timeout"] == "10"


def test_timeout_on_every_model(clock):
    client = make_client(clock, *[(1, httpx.ConnectTimeout("t"))] * 3)
    with pytest.raises(GeminiUnavailableError, match="too long"):
        run(client)
    assert models_used(client) == MODELS


def test_no_sleep_past_the_deadline(clock):
    client = make_client(clock, (8, BUSY), (0, OK))
    assert run(client, total=10) is OK
    assert clock.sleeps == []
    assert models_used(client) == MODELS[:2]


def test_nothing_starts_without_a_second_left(clock):
    client = make_client(clock)
    with pytest.raises(GeminiUnavailableError):
        run(client, total=0.9)
    client.models.generate_content.assert_not_called()


def test_config_is_copied_not_changed(clock):
    config = types.GenerateContentConfig(response_mime_type="application/json")
    client = make_client(clock, (0, OK))
    run(client, config=config)
    sent = client.models.generate_content.call_args.kwargs["config"]
    assert config.http_options is None
    assert sent.response_mime_type == "application/json"
    assert sent.http_options.timeout == 12000


def structured(client, **kwargs):
    with patch.object(GeminiClient, "get_client", return_value=client):
        return GeminiClient.generate_structured(
            "secret prompt", Out, total_seconds=25, attempt_seconds=12, **kwargs
        )


def test_structured_returns_validated_object(clock):
    client = make_client(clock, (0, OK))
    assert structured(client, system_instruction="rules").value == 7
    config = client.models.generate_content.call_args.kwargs["config"]
    assert config.response_mime_type == "application/json"
    assert config.response_schema is Out
    assert config.system_instruction == "rules"
    assert config.http_options.timeout == 12000


@pytest.mark.parametrize(
    "outcome",
    [
        SimpleNamespace(text="not json RAW-DETAIL"),
        SimpleNamespace(text='{"value": "RAW-DETAIL"}'),
        SimpleNamespace(text=None),
        ValueError("boom RAW-DETAIL"),
    ],
)
def test_structured_failures_hide_raw_text(clock, caplog, outcome):
    client = make_client(clock, (0, outcome))
    with pytest.raises(GeminiUnavailableError) as info:
        structured(client)
    assert info.value.detail == GeminiClient.FAILED_MESSAGE
    assert "RAW-DETAIL" not in caplog.text
    assert "secret prompt" not in caplog.text


def test_structured_without_api_key(settings):
    settings.GEMINI_API_KEY = ""
    with pytest.raises(GeminiUnavailableError, match="not configured"):
        GeminiClient.generate_structured("x", Out, total_seconds=5, attempt_seconds=5)


def test_long_calls_use_the_long_limits(clock, settings):
    """Lecture summaries and homework grading go through this delegate."""
    settings.GEMINI_LONG_DEADLINE_SECONDS = 240
    settings.GEMINI_LONG_ATTEMPT_TIMEOUT_SECONDS = 120
    client = make_client(clock, (200, httpx.ReadTimeout("t")), (0, OK))
    GeminiAIService._generate_content_with_fallback(
        client, "x", types.GenerateContentConfig()
    )
    assert timeouts_used(client) == [120000, 40000]


def test_upload_and_delete_have_time_limits():
    client = MagicMock()
    GeminiClient.upload_file(client, "/tmp/a.mp4", "video/mp4", timeout_seconds=120)
    config = client.files.upload.call_args.kwargs["config"]
    assert config.mime_type == "video/mp4"
    assert config.http_options.timeout == 120000

    GeminiClient.delete_file(client, "files/a")
    assert client.files.delete.call_args.kwargs["config"].http_options.timeout == 30000
    client.files.delete.side_effect = RuntimeError("gone")
    GeminiClient.delete_file(client, "files/a")  # best effort: no error
