"""MCP server: Sokhan's Persian speech-to-text as tools for AI agents.

Run ``sokhan-mcp`` (stdio transport) from an MCP client such as Claude
Desktop, Cursor or VS Code. Configuration comes from the environment:

- ``SOKHAN_API_URL``   - the Sokhan API (default ``http://localhost:8000``)
- ``SOKHAN_API_TOKEN`` - an API token (shown once at sign-in, or the bot's
  connect code); required
- ``SOKHAN_MCP_ROOT``  - optional directory the agent may upload from
- ``SOKHAN_MCP_MAX_UPLOAD_MB`` - local size guard (default 200)

Blocking HTTP calls run in worker threads so the server stays responsive.
"""

from __future__ import annotations

import asyncio
from typing import Any

from mcp.server.mcpserver import MCPServer

from sokhan_mcp import __version__
from sokhan_mcp.api import MCPSettings, SokhanAPI

INSTRUCTIONS = (
    "Sokhan transcribes Persian (and English) speech. Use transcribe_audio for a "
    "local audio/video file; long files may need get_job to poll. list_transcripts "
    "pages through the archive and search_transcripts finds text in it. Transcripts carry "
    "Persian punctuation; SRT/VTT exports flag low-confidence spans with a warning mark."
)


def build_server(api: SokhanAPI) -> MCPServer:
    server: MCPServer = MCPServer(
        name="sokhan",
        title="Sokhan - Persian speech-to-text",
        instructions=INSTRUCTIONS,
        version=__version__,
    )

    @server.tool(description="Transcribe a local audio or video file and wait for the text.")
    async def transcribe_audio(
        path: str,
        language: str = "fa",
        want_summary: bool = False,
        wait_seconds: float = 600.0,
    ) -> dict[str, Any]:
        """Upload ``path`` and wait up to ``wait_seconds`` for the transcript.

        language: "fa" (default), "en" or "auto". When the job is still
        running at the deadline, the status is returned with the job id so
        get_job can be polled later.
        """
        job_id = await asyncio.to_thread(api.submit, path, language, want_summary)
        job = await asyncio.to_thread(api.wait, job_id, wait_seconds)
        return {
            "job_id": job_id,
            "status": job.get("status"),
            "progress": job.get("progress"),
            "text": job.get("text"),
            "summary": job.get("summary"),
            "error": job.get("error"),
            "duration_seconds": job.get("duration_seconds"),
        }

    @server.tool(description="Status, progress, text and summary of a transcription job.")
    async def get_job(job_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(api.get_job, job_id)

    @server.tool(description="Download a completed transcript as txt, srt, vtt or json.")
    async def get_transcript(job_id: str, format: str = "srt") -> str:
        return await asyncio.to_thread(api.transcript, job_id, format)

    @server.tool(
        description=(
            "Search the user's transcript archive. Matching ignores Persian spelling "
            "variants (Arabic letters, diacritics, Persian/Latin digits)."
        )
    )
    async def search_transcripts(query: str) -> list[dict[str, Any]]:
        return await asyncio.to_thread(api.search, query)

    @server.tool(
        description=(
            "List the user's transcriptions, newest first. Returns items, total and "
            "next_cursor; pass next_cursor as `before` to get older ones."
        )
    )
    async def list_transcripts(limit: int = 20, before: str | None = None) -> dict[str, Any]:
        return await asyncio.to_thread(api.list_jobs, limit, before)

    @server.tool(description="The user's plan, monthly minutes used/reserved/remaining.")
    async def get_quota() -> dict[str, Any]:
        return await asyncio.to_thread(api.quota)

    @server.tool(description="Queue a failed job again on its stored audio.")
    async def retry_job(job_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(api.retry, job_id)

    return server


def main() -> None:
    api = SokhanAPI(MCPSettings.from_env())
    try:
        build_server(api).run("stdio")
    finally:
        api.close()


if __name__ == "__main__":  # pragma: no cover
    main()
