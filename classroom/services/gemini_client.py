"""Shared Gemini access: client creation, backup models and time limits."""

import logging
import math
import os
import time

import httpx
from django.conf import settings
from google import genai
from google.genai import types

from classroom.services.errors import GeminiUnavailableError, SmartClassError

logger = logging.getLogger(__name__)

_TIMEOUT_TYPES: tuple[type[BaseException], ...] = (httpx.TimeoutException,)
try:  # newer google-genai releases may use httpx2 as their transport
    import httpx2

    _TIMEOUT_TYPES += (httpx2.TimeoutException,)
except ImportError:
    pass


class GeminiClient:
    FALLBACK_MODELS = (
        "gemini-3.5-flash",
        "gemini-3.1-flash-lite",
    )
    MIN_ATTEMPT_SECONDS = 1.0
    BUSY_RETRY_DELAY_SECONDS = 1.5
    # The Gemini API rejects a server deadline below this value.
    MIN_SERVER_TIMEOUT_SECONDS = 10

    TIME_UP_MESSAGE = "The AI service took too long to respond. Please try again in a moment."
    FAILED_MESSAGE = "The AI service could not complete the request. Please try again in a moment."

    @staticmethod
    def get_client() -> genai.Client:
        raw_key = getattr(settings, "GEMINI_API_KEY", None)
        if raw_key is None:
            raw_key = os.environ.get("GEMINI_API_KEY", "")
        api_key = str(raw_key).strip()
        if not api_key:
            raise GeminiUnavailableError(
                "GEMINI_API_KEY is not configured; synthetic AI fallback is disabled."
            )
        return genai.Client(api_key=api_key)

    @classmethod
    def candidate_models(cls) -> list[str]:
        primary = str(
            getattr(settings, "GEMINI_MODEL", "gemini-3.5-flash-lite")
            or "gemini-3.5-flash-lite"
        ).strip()
        return list(dict.fromkeys([primary, *cls.FALLBACK_MODELS]))

    @classmethod
    def generate(cls, contents, config, *, total_seconds, attempt_seconds, client=None):
        """Call Gemini, using backup models, within `total_seconds` overall."""
        deadline = time.monotonic() + total_seconds
        client = client or cls.get_client()
        candidates = cls.candidate_models()
        last_exc: Exception | None = None
        for idx, model in enumerate(candidates):
            is_last = idx == len(candidates) - 1
            for attempt in range(2):
                remaining = deadline - time.monotonic()
                if remaining < cls.MIN_ATTEMPT_SECONDS:
                    raise GeminiUnavailableError(cls.TIME_UP_MESSAGE) from last_exc
                try:
                    return client.models.generate_content(
                        model=model,
                        contents=contents,
                        config=cls._with_timeout(config, min(attempt_seconds, remaining)),
                    )
                except Exception as exc:
                    last_exc = exc
                    msg = str(exc).lower()
                    if cls._is_timeout(exc, msg):
                        # Waiting on the same model again rarely helps: move on.
                        if not is_last:
                            break
                        raise GeminiUnavailableError(cls.TIME_UP_MESSAGE) from exc
                    is_busy = (
                        "503" in msg
                        or "unavailable" in msg
                        or "high demand" in msg
                        or "429" in msg
                    )
                    is_missing_model = "404" in msg or "not_found" in msg
                    if is_busy and attempt == 0:
                        pause = cls.BUSY_RETRY_DELAY_SECONDS
                        if deadline - time.monotonic() - pause >= cls.MIN_ATTEMPT_SECONDS:
                            time.sleep(pause)
                            continue
                        if not is_last:
                            break
                        raise GeminiUnavailableError(cls.TIME_UP_MESSAGE) from exc
                    if (is_busy or is_missing_model) and not is_last:
                        break
                    raise
        raise last_exc  # type: ignore[misc]

    @classmethod
    def generate_structured(
        cls, contents, schema, *, total_seconds, attempt_seconds, system_instruction=None
    ):
        """Return a validated `schema` object, or raise a SmartClassError."""
        try:
            response = cls.generate(
                contents,
                types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=schema,
                    system_instruction=system_instruction,
                ),
                total_seconds=total_seconds,
                attempt_seconds=attempt_seconds,
            )
            return schema.model_validate_json(response.text)
        except SmartClassError:
            raise
        except Exception as exc:
            # Exception text can echo prompt or reply content, so log only its kind.
            logger.warning(
                "Gemini request failed: %s (code=%s)",
                type(exc).__name__,
                getattr(exc, "code", None),
            )
            raise GeminiUnavailableError(cls.FAILED_MESSAGE) from exc

    @classmethod
    def upload_file(cls, client, path: str, mime_type: str, *, timeout_seconds):
        """Upload a file; the limit applies to each request of the upload."""
        return client.files.upload(
            file=path,
            config=types.UploadFileConfig(
                mime_type=mime_type,
                http_options=types.HttpOptions(timeout=cls._millis(timeout_seconds)),
            ),
        )

    @classmethod
    def delete_file(cls, client, name: str, *, timeout_seconds=30) -> None:
        """Best-effort removal of an uploaded file."""
        try:
            client.files.delete(
                name=name,
                config=types.DeleteFileConfig(
                    http_options=types.HttpOptions(timeout=cls._millis(timeout_seconds))
                ),
            )
        except Exception as exc:
            logger.warning("Could not delete an uploaded Gemini file: %s", type(exc).__name__)

    @classmethod
    def _millis(cls, seconds) -> int:
        return int(max(seconds, cls.MIN_ATTEMPT_SECONDS) * 1000)

    @classmethod
    def _with_timeout(cls, config, seconds):
        config = config if config is not None else types.GenerateContentConfig()
        options = config.http_options or types.HttpOptions()
        server_seconds = max(cls.MIN_SERVER_TIMEOUT_SECONDS, math.ceil(seconds))
        options = options.model_copy(
            update={
                "timeout": cls._millis(seconds),
                "headers": {
                    **(options.headers or {}),
                    "X-Server-Timeout": str(server_seconds),
                },
            }
        )
        return config.model_copy(update={"http_options": options})

    @staticmethod
    def _is_timeout(exc: Exception, msg: str) -> bool:
        return (
            isinstance(exc, _TIMEOUT_TYPES)
            or "504" in msg
            or "deadline" in msg
            or "timed out" in msg
        )
