"""The MCP server's REST client and tool surface (audit MCP-01)."""

import asyncio
import json

import httpx
import pytest
from sokhan_mcp.api import MCPSettings, SokhanAPI, SokhanAPIError
from sokhan_mcp.server import build_server

JOB_ID = "3f2a9c4e-1b7d-4e0a-9c55-2d7f1e0b8a61"


def _api(handler, tmp_path=None, **settings):
    config = MCPSettings(api_url="http://api.test", api_token="tok", **settings)
    return SokhanAPI(config, transport=httpx.MockTransport(handler), sleep=lambda s: None)


@pytest.fixture()
def clip(tmp_path):
    path = tmp_path / "talk.wav"
    path.write_bytes(b"RIFF....WAVE")
    return path


def test_settings_require_a_token():
    with pytest.raises(SokhanAPIError, match="SOKHAN_API_TOKEN"):
        MCPSettings.from_env({})
    settings = MCPSettings.from_env({"SOKHAN_API_TOKEN": "t", "SOKHAN_API_URL": "http://x/"})
    assert settings.api_url == "http://x"


def test_submit_and_wait_until_completed(clip):
    states = iter(["queued", "processing", "completed"])
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path))
        assert request.headers["Authorization"] == "Bearer tok"
        if request.method == "POST":
            assert b'name="language"' in request.content
            return httpx.Response(201, json={"id": JOB_ID, "status": "queued"})
        status = next(states)
        return httpx.Response(
            200,
            json={
                "id": JOB_ID,
                "status": status,
                "text": "سلام" if status == "completed" else None,
            },
        )

    api = _api(handler)
    job_id = api.submit(str(clip))
    job = api.wait(job_id, timeout_seconds=60)
    assert job["status"] == "completed"
    assert job["text"] == "سلام"
    assert seen[0] == ("POST", "/jobs")


@pytest.mark.parametrize(
    ("detail", "needle"),
    [
        (
            {"code": "file_too_long", "plan": "free", "file_minutes": 14, "max_file_minutes": 10},
            "per file",
        ),
        (
            {"code": "quota_exceeded", "plan": "free", "remaining_minutes": 2, "limit_minutes": 30},
            "2 of 30",
        ),
    ],
)
def test_plan_limits_become_readable_errors(clip, detail, needle):
    api = _api(lambda request: httpx.Response(402, json={"detail": detail}))
    with pytest.raises(SokhanAPIError, match=needle):
        api.submit(str(clip))


def test_local_file_guards(tmp_path, clip):
    api = _api(lambda request: pytest.fail("no request expected"))
    with pytest.raises(SokhanAPIError, match="not found"):
        api.submit(str(tmp_path / "missing.wav"))
    text_file = tmp_path / "notes.txt"
    text_file.write_text("x")
    with pytest.raises(SokhanAPIError, match="unsupported file type"):
        api.submit(str(text_file))
    with pytest.raises(SokhanAPIError, match="language"):
        api.submit(str(clip), language="de-DE")


def test_allowed_root_confines_uploads(tmp_path, clip):
    inside = tmp_path / "inbox"
    inside.mkdir()
    api = _api(lambda request: pytest.fail("no request expected"), allowed_root=inside.resolve())
    with pytest.raises(SokhanAPIError, match="SOKHAN_MCP_ROOT"):
        api.submit(str(clip))


def test_invalid_job_ids_never_reach_the_api():
    api = _api(lambda request: pytest.fail("no request expected"))
    for bad in ["../quota", "a/b", ""]:
        with pytest.raises(SokhanAPIError, match="invalid job id"):
            api.get_job(bad)


def test_transcript_formats_and_not_ready():
    def handler(request):
        if request.url.params.get("format") == "srt":
            return httpx.Response(409, json={"detail": "job is not completed yet"})
        return httpx.Response(200, text="WEBVTT")

    api = _api(handler)
    assert api.transcript(JOB_ID, "vtt") == "WEBVTT"
    with pytest.raises(SokhanAPIError, match="not completed"):
        api.transcript(JOB_ID, "srt")
    with pytest.raises(SokhanAPIError, match="format"):
        api.transcript(JOB_ID, "docx")


def test_revoked_token_is_explained():
    api = _api(lambda request: httpx.Response(401, json={"detail": "invalid token"}))
    with pytest.raises(SokhanAPIError, match="token was rejected"):
        api.quota()


def test_server_exposes_the_documented_tools(clip):
    def handler(request):
        if request.url.path == "/quota":
            return httpx.Response(200, json={"plan": "free", "remaining_minutes": 30})
        if request.method == "POST":
            return httpx.Response(201, json={"id": JOB_ID, "status": "queued"})
        return httpx.Response(200, json={"id": JOB_ID, "status": "completed", "text": "متن"})

    server = build_server(_api(handler))

    async def scenario():
        tools = {tool.name for tool in await server.list_tools()}
        quota = await server.call_tool("get_quota", {})
        transcribed = await server.call_tool("transcribe_audio", {"path": str(clip)})
        return tools, quota, transcribed

    tools, quota, transcribed = asyncio.run(scenario())
    assert tools == {
        "transcribe_audio",
        "get_job",
        "get_transcript",
        "search_transcripts",
        "list_transcripts",
        "get_quota",
        "retry_job",
    }
    assert "free" in json.dumps(quota, default=str, ensure_ascii=False)
    assert "متن" in json.dumps(transcribed, default=str, ensure_ascii=False)


def test_list_transcripts_pages_with_the_cursor():
    pages = {
        None: {"items": [{"id": "b"}], "total": 2, "next_cursor": "c1"},
        "c1": {"items": [{"id": "a"}], "total": 2, "next_cursor": None},
    }
    seen = []

    def handler(request):
        before = request.url.params.get("before")
        seen.append((request.url.params.get("limit"), before))
        if before == "broken":
            return httpx.Response(422, json={"detail": "invalid cursor"})
        return httpx.Response(200, json=pages[before])

    api = _api(handler)
    first = api.list_jobs(limit=1)
    second = api.list_jobs(limit=1, before=first["next_cursor"])
    assert [first["items"][0]["id"], second["items"][0]["id"]] == ["b", "a"]
    assert second["next_cursor"] is None
    assert seen == [("1", None), ("1", "c1")]
    with pytest.raises(SokhanAPIError, match="next_cursor"):
        api.list_jobs(before="broken")
    with pytest.raises(SokhanAPIError, match="between 1 and 200"):
        api.list_jobs(limit=0)
