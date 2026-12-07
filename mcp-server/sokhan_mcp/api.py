"""Synchronous client for the Sokhan REST API used by the MCP tools.

Kept free of MCP types so it can be tested with ``httpx.MockTransport`` and
reused from scripts. Every failure surfaces as :class:`SokhanAPIError` with a
message an agent can act on (quota exhausted, file too long, not found...).
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

AUDIO_SUFFIXES = frozenset({".mp3", ".m4a", ".mp4", ".wav", ".ogg", ".opus", ".webm", ".flac"})
TRANSCRIPT_FORMATS = ("txt", "srt", "vtt", "json")
LANGUAGES = ("fa", "en", "auto")
_JOB_ID = re.compile(r"^[0-9a-fA-F-]{8,64}$")
_FINAL = ("completed", "failed")


class SokhanAPIError(Exception):
    """A request failed; the message is meant for the agent to read."""


@dataclass(frozen=True)
class MCPSettings:
    api_url: str
    api_token: str
    # Optional confinement: when set, only files under this directory may be
    # uploaded, so an agent cannot ship arbitrary local media elsewhere.
    allowed_root: Path | None = None
    max_upload_mb: int = 200
    timeout_seconds: float = 120.0

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> MCPSettings:
        env = os.environ if environ is None else environ
        api_url = env.get("SOKHAN_API_URL", "http://localhost:8000").rstrip("/")
        token = env.get("SOKHAN_API_TOKEN", "")
        if not token:
            raise SokhanAPIError(
                "SOKHAN_API_TOKEN is not set: copy the API token shown at sign-in "
                "(or the bot's connect code) into the MCP server's environment"
            )
        root = env.get("SOKHAN_MCP_ROOT", "").strip()
        return cls(
            api_url=api_url,
            api_token=token,
            allowed_root=Path(root).expanduser().resolve() if root else None,
            max_upload_mb=int(env.get("SOKHAN_MCP_MAX_UPLOAD_MB", "200")),
        )


def _detail(response: httpx.Response) -> Any:
    try:
        return response.json().get("detail")
    except (ValueError, AttributeError):
        return None


class SokhanAPI:
    def __init__(
        self,
        settings: MCPSettings,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.settings = settings
        self._sleep = sleep
        self._client = httpx.Client(
            base_url=settings.api_url,
            headers={"Authorization": f"Bearer {settings.api_token}"},
            timeout=settings.timeout_seconds,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    # -- helpers ---------------------------------------------------------------

    def _check(self, response: httpx.Response, expected: int = 200) -> httpx.Response:
        if response.status_code == expected:
            return response
        detail = _detail(response)
        if response.status_code == 401:
            raise SokhanAPIError("the API token was rejected (revoked or wrong SOKHAN_API_TOKEN)")
        if response.status_code == 402 and isinstance(detail, dict):
            if detail.get("code") == "file_too_long":
                raise SokhanAPIError(
                    f"file is {detail.get('file_minutes')} minutes; the "
                    f"{detail.get('plan')} plan allows {detail.get('max_file_minutes')} per file"
                )
            raise SokhanAPIError(
                f"monthly quota cannot fit this file: {detail.get('remaining_minutes')} of "
                f"{detail.get('limit_minutes')} minutes left on the {detail.get('plan')} plan"
            )
        if response.status_code == 404:
            raise SokhanAPIError("not found (unknown job id, or it belongs to another account)")
        message = detail if isinstance(detail, str) else f"HTTP {response.status_code}"
        raise SokhanAPIError(f"Sokhan API error: {message}")

    @staticmethod
    def _job_path(job_id: str) -> str:
        if not _JOB_ID.match(job_id or ""):
            raise SokhanAPIError(f"invalid job id: {job_id!r}")
        return f"/jobs/{quote(job_id, safe='')}"

    def resolve_audio_path(self, path: str) -> Path:
        """Validate a local file before it is uploaded."""
        candidate = Path(path).expanduser()
        try:
            resolved = candidate.resolve(strict=True)
        except (FileNotFoundError, OSError) as exc:
            raise SokhanAPIError(f"file not found: {path}") from exc
        if not resolved.is_file():
            raise SokhanAPIError(f"not a file: {path}")
        root = self.settings.allowed_root
        if root is not None and not resolved.is_relative_to(root):
            raise SokhanAPIError(f"file is outside SOKHAN_MCP_ROOT ({root})")
        if resolved.suffix.lower() not in AUDIO_SUFFIXES:
            raise SokhanAPIError(
                f"unsupported file type {resolved.suffix or '(none)'}; "
                f"use one of {', '.join(sorted(AUDIO_SUFFIXES))}"
            )
        if resolved.stat().st_size > self.settings.max_upload_mb * 1024 * 1024:
            raise SokhanAPIError(f"file is larger than {self.settings.max_upload_mb} MB")
        return resolved

    # -- API calls -------------------------------------------------------------

    def submit(self, path: str, language: str = "fa", want_summary: bool = False) -> str:
        if language not in LANGUAGES:
            raise SokhanAPIError(f"language must be one of {', '.join(LANGUAGES)}")
        audio = self.resolve_audio_path(path)
        with audio.open("rb") as handle:
            response = self._client.post(
                "/jobs",
                data={"language": language, "want_summary": "true" if want_summary else "false"},
                files={"file": (audio.name, handle)},
            )
        return str(self._check(response, expected=201).json()["id"])

    def get_job(self, job_id: str) -> dict[str, Any]:
        return self._check(self._client.get(self._job_path(job_id))).json()

    def wait(
        self, job_id: str, timeout_seconds: float, poll_seconds: float = 3.0
    ) -> dict[str, Any]:
        deadline = time.monotonic() + max(0.0, timeout_seconds)
        while True:
            job = self.get_job(job_id)
            if job.get("status") in _FINAL or time.monotonic() >= deadline:
                return job
            self._sleep(poll_seconds)

    def transcript(self, job_id: str, fmt: str = "txt") -> str:
        if fmt not in TRANSCRIPT_FORMATS:
            raise SokhanAPIError(f"format must be one of {', '.join(TRANSCRIPT_FORMATS)}")
        response = self._client.get(f"{self._job_path(job_id)}/transcript", params={"format": fmt})
        if response.status_code == 409:
            raise SokhanAPIError("the job has not completed yet")
        return self._check(response).text

    def list_jobs(self, limit: int = 20, before: str | None = None) -> dict[str, Any]:
        """One page of the archive, newest first: items, total, next_cursor."""
        if not 1 <= limit <= 200:
            raise SokhanAPIError("limit must be between 1 and 200")
        params: dict[str, Any] = {"limit": limit}
        if before:
            params["before"] = before
        response = self._client.get("/jobs", params=params)
        if response.status_code == 422:
            raise SokhanAPIError("invalid cursor: pass next_cursor from the previous page as is")
        return self._check(response).json()

    def search(self, query: str) -> list[dict[str, Any]]:
        return self._check(self._client.get("/search", params={"q": query})).json()["items"]

    def quota(self) -> dict[str, Any]:
        return self._check(self._client.get("/quota")).json()

    def retry(self, job_id: str) -> dict[str, Any]:
        response = self._client.post(f"{self._job_path(job_id)}/retry")
        if response.status_code == 409:
            raise SokhanAPIError("only failed jobs can be retried")
        if response.status_code == 410:
            raise SokhanAPIError("the audio is no longer stored on the server; upload it again")
        return self._check(response, expected=202).json()
