"""End-to-end: the MCP server's client against the real API (audit MCP-01).

Runs when the optional ``sokhan-mcp`` package is installed (CI installs it):
upload through the MCP client, wait for the inline pipeline, fetch an SRT,
search the archive and read the quota - all against the FastAPI app.
"""

import pytest

sokhan_mcp_api = pytest.importorskip("sokhan_mcp.api")
httpx = pytest.importorskip("httpx")


class ViaTestClient(httpx.BaseTransport):
    """Route the MCP client's requests through FastAPI's TestClient."""

    def __init__(self, client):
        self.client = client

    def handle_request(self, request):
        headers = {
            key: value
            for key, value in request.headers.items()
            if key.lower() not in ("host", "content-length")
        }
        response = self.client.request(
            request.method,
            request.url.raw_path.decode("ascii"),
            headers=headers,
            content=request.read(),
        )
        return httpx.Response(
            response.status_code, headers=response.headers, content=response.content
        )


def test_mcp_client_round_trip(client, auth, seeded_user, fake_engine, tmp_path, wav_factory):
    clip = tmp_path / "salam.wav"
    clip.write_bytes(wav_factory(2.0))
    settings = sokhan_mcp_api.MCPSettings(
        api_url=str(client.base_url), api_token=seeded_user["token"]
    )
    api = sokhan_mcp_api.SokhanAPI(settings, transport=ViaTestClient(client))

    job_id = api.submit(str(clip), language="fa")
    job = api.wait(job_id, timeout_seconds=20, poll_seconds=0.2)
    assert job["status"] == "completed"
    assert job["text"]

    srt = api.transcript(job_id, "srt")
    assert "-->" in srt
    assert [item["id"] for item in api.search("")] == [job_id]
    page = api.list_jobs(limit=1)
    assert [item["id"] for item in page["items"]] == [job_id]
    assert page["total"] == 1 and page["next_cursor"] is None
    assert api.quota()["used_minutes"] > 0

    with pytest.raises(sokhan_mcp_api.SokhanAPIError, match="only failed jobs"):
        api.retry(job_id)
