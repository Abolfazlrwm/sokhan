"""The relay between the bot Space and the Telegram Bot API, on Vercel.

Hugging Face does not let Spaces connect to api.telegram.org, so the Space
cannot download a voice message or send a transcript by itself. A Vercel
project whose only file is a vercel.json with two rewrites forwards those
requests; none of our code runs there. The rewrites match this bot's token
and nothing else, and caching is off, so Vercel keeps no copy of a file it
passes on.

sync_bot_space.py calls deploy_relay() when VERCEL_TOKEN is set and stores
the address it returns as the Space's TELEGRAM_API_ROOT variable.
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

PROJECT = "sokhan-telegram-relay"
VERCEL_API = "https://api.vercel.com"
TELEGRAM = "https://api.telegram.org"


class VercelError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"Vercel answered {status}: {message}")
        self.status = status


def bot_id(bot_token: str) -> str:
    """The number before the colon of a bot token: the bot's public user id."""
    match = re.fullmatch(r"([0-9]+):[A-Za-z0-9_-]+", bot_token)
    if not match:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not in the form <bot id>:<secret>")
    return match.group(1)


def relay_config(bot_id: str) -> dict[str, Any]:
    """vercel.json: one bot's method calls and file downloads, never cached."""
    token = f"bot{bot_id}:[\\w-]+"
    return {
        "rewrites": [
            {"source": f"/:call({token}/\\w+)", "destination": f"{TELEGRAM}/:call"},
            {"source": f"/file/:path({token}/.+)", "destination": f"{TELEGRAM}/file/:path"},
        ],
        "headers": [
            {
                "source": "/(.*)",
                "headers": [{"key": "x-vercel-enable-rewrite-caching", "value": "0"}],
            }
        ],
    }


class Vercel:
    """The REST calls the relay needs, made in the token's default team."""

    def __init__(self, token: str) -> None:
        self._token = token
        self._team = ""
        user = self.request("GET", "/v2/user")["user"]
        self._team = user.get("defaultTeamId") or ""

    def request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        params: dict[str, str] | None = None,
    ) -> Any:
        query = dict(params or {})
        if self._team:
            query["teamId"] = self._team
        url = f"{VERCEL_API}{path}" + (f"?{urllib.parse.urlencode(query)}" if query else "")
        request = urllib.request.Request(
            url,
            data=None if body is None else json.dumps(body).encode("utf-8"),
            method=method,
            headers={"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            try:
                detail = json.loads(detail)["error"]["message"]
            except (ValueError, KeyError, TypeError):
                pass
            raise VercelError(error.code, f"{method} {path}: {detail}") from None


def fetch_json(url: str) -> Any:
    """The JSON answer to a GET whatever its status; None when the answer is not JSON."""
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            payload = response.read()
    except urllib.error.HTTPError as error:
        payload = error.read()
    except OSError:
        return None
    try:
        return json.loads(payload)
    except ValueError:
        return None


def ensure_project(vercel: Vercel) -> None:
    try:
        vercel.request("GET", f"/v9/projects/{PROJECT}")
    except VercelError as error:
        if error.status != 404:
            raise
        vercel.request("POST", "/v11/projects", {"name": PROJECT, "framework": None})


def wait_until_ready(vercel: Vercel, deployment_id: str, timeout_seconds: int) -> None:
    deadline = time.monotonic() + timeout_seconds
    state = None
    while time.monotonic() < deadline:
        deployment = vercel.request("GET", f"/v13/deployments/{deployment_id}")
        state = deployment.get("readyState")
        if state in {"ERROR", "CANCELED"}:
            raise SystemExit(
                f"the relay deployment ended in {state}: {deployment.get('errorMessage')}"
            )
        if deployment.get("aliasError"):
            raise SystemExit(f"the relay got no address: {deployment['aliasError'].get('message')}")
        if state == "READY" and deployment.get("aliasAssigned"):
            return
        time.sleep(5)
    raise SystemExit(f"the relay was not ready within {timeout_seconds} s (last state {state})")


def production_domain(vercel: Vercel) -> str:
    """The project's own vercel.app domain; the shortest one if Vercel gave it several."""
    domains = vercel.request(
        "GET",
        f"/v9/projects/{PROJECT}/domains",
        params={"production": "true", "redirects": "false"},
    )["domains"]
    names = [domain["name"] for domain in domains if domain["name"].endswith(".vercel.app")]
    if not names:
        raise SystemExit(f"the Vercel project {PROJECT} has no vercel.app domain")
    return min(names, key=len)


def check_relay(root: str, bot_token: str, attempts: int = 6) -> None:
    """The relay passes this bot's getMe to Telegram and refuses any other bot."""
    for attempt in range(1, attempts + 1):
        answer = fetch_json(f"{root}/bot{bot_token}/getMe")
        if isinstance(answer, dict) and answer.get("ok"):
            break
        if attempt == attempts:
            raise SystemExit(f"{root} did not pass getMe on to Telegram")
        time.sleep(10)
    # A made-up token of another bot: Telegram would refuse it in JSON, while
    # the relay should not forward it at all.
    other = fetch_json(f"{root}/bot1:{'A' * 35}/getMe")
    if isinstance(other, dict) and "ok" in other:
        raise SystemExit(f"{root} forwards requests for other bots")


def deploy_relay(vercel_token: str, bot_token: str, timeout_seconds: int = 600) -> str:
    """Deploy the relay for this bot; its address once it has passed check_relay."""
    config = relay_config(bot_id(bot_token))
    vercel = Vercel(vercel_token)
    ensure_project(vercel)
    deployment = vercel.request(
        "POST",
        "/v13/deployments",
        {
            "name": PROJECT,
            "project": PROJECT,
            "target": "production",
            "files": [
                {"file": "vercel.json", "data": json.dumps(config, indent=2), "encoding": "utf-8"}
            ],
            "projectSettings": {"framework": None},
        },
        params={"skipAutoDetectionConfirmation": "1"},
    )
    wait_until_ready(vercel, deployment["id"], timeout_seconds)
    root = f"https://{production_domain(vercel)}"
    check_relay(root, bot_token)
    return root
