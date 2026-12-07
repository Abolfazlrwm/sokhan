# Sokhan MCP server

A [Model Context Protocol](https://modelcontextprotocol.io) server that gives
AI agents (Claude Desktop, Cursor, VS Code, any MCP client) Persian-first
speech-to-text through **your own** Sokhan instance. It talks to the Sokhan
REST API with your API token; audio never goes anywhere else.

## Tools

| Tool | What it does |
| --- | --- |
| `transcribe_audio(path, language="fa", want_summary=False, wait_seconds=600)` | uploads a local audio/video file and waits for the transcript (returns the job id if it is still running at the deadline) |
| `get_job(job_id)` | status, progress, text, summary or failure reason |
| `get_transcript(job_id, format="srt")` | `txt`, `srt`, `vtt` or `json` export of a completed job |
| `list_transcripts(limit=20, before=None)` | the archive newest first, one page at a time (`next_cursor` → `before`) |
| `search_transcripts(query)` | archive search that ignores Persian spelling variants |
| `get_quota()` | plan and monthly minutes used / reserved / remaining |
| `retry_job(job_id)` | re-queue a failed job on its stored audio |

## Install and configure

```bash
pip install -e mcp-server        # from a checkout of the repository
```

| Variable | Required | Meaning |
| --- | --- | --- |
| `SOKHAN_API_TOKEN` | yes | API token shown once at sign-in (or the Telegram bot's connect code) |
| `SOKHAN_API_URL` | no | Sokhan API base URL, default `http://localhost:8000` |
| `SOKHAN_MCP_ROOT` | no | only files under this directory may be uploaded |
| `SOKHAN_MCP_MAX_UPLOAD_MB` | no | local size guard, default `200` (the server enforces `MAX_UPLOAD_MB` too) |

Claude Desktop (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "sokhan": {
      "command": "sokhan-mcp",
      "env": {
        "SOKHAN_API_URL": "http://localhost:8000",
        "SOKHAN_API_TOKEN": "paste-your-token",
        "SOKHAN_MCP_ROOT": "/home/me/recordings"
      }
    }
  }
}
```

## Safety

- Only files with an audio/video extension are uploaded, after the size
  check; `SOKHAN_MCP_ROOT` confines uploads to one directory.
- Job ids are validated before they reach a URL.
- Plan limits come back as readable errors (`file is 14 minutes; the free
  plan allows 10 per file`) so the agent can explain them.

## Tests

```bash
pytest mcp-server/tests                      # client + tool surface
pytest backend/tests/test_mcp_integration.py # round trip against the real API
```
