"""The real bot check, against one recorded from Chirp's own page."""

import json
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from app.chirp import botcheck

RECORDED = json.loads(Path("tests/fixtures/bot_check.json").read_text())
TOKEN = "made-up-token"


def chirp(calls: list[httpx.Request], broken: str = "") -> httpx.AsyncClient:
    """Answers like the recording. The path in `broken` gives an empty answer."""
    answers = {
        "/api/v1/session": httpx.Response(201, json={"token": TOKEN}),
        "/api/v1/boot": httpx.Response(200, text=RECORDED["script"]),
        "/api/v1/challenge": httpx.Response(200, json=RECORDED["challenge"]),
        "/api/v1/validate": httpx.Response(200, json={"ok": True, "ttlMs": 150_000}),
    }

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        path = request.url.path
        return httpx.Response(200, json={}) if path == broken else answers[path]

    return httpx.AsyncClient(base_url="http://chirp", transport=httpx.MockTransport(answer))


@pytest.fixture(autouse=True)
def fresh_counters():
    botcheck._counters.clear()


async def test_same_answers_as_the_browser(monkeypatch):
    calls = []
    async with chirp(calls) as http:
        approval = await botcheck.approve(http, None)
    steps = [c.url.path.rsplit("/")[-1] for c in calls]
    assert steps == ["session", "boot", "challenge", "validate"]
    sent = json.loads(calls[-1].content)
    assert (sent["pow"], sent["proof"]) == (RECORDED["pow"], RECORDED["proof"])
    assert calls[-1].headers["x-seq"] == "1"
    assert (approval.token, approval.ttl_seconds) == (TOKEN, 150)

    monkeypatch.setattr(botcheck.time, "time", lambda: 1798395212)
    signed = botcheck.headers(approval, "GET", "/api/v1/typeahead?q=te")
    assert signed == {
        "x-session": TOKEN,
        "x-ts": "1798395212000",
        "x-seq": "2",
        "x-sig": RECORDED["signature"],
        "x-edge-key": "0506c1658302",
    }


async def test_renewing_keeps_the_token_and_the_count():
    calls = []
    async with chirp(calls) as http:
        await botcheck.approve(http, None)
        calls.clear()
        approval = await botcheck.approve(http, TOKEN)
    assert approval.token == TOKEN
    assert "/api/v1/session" not in [c.url.path for c in calls]
    assert calls[-1].headers["x-seq"] == "2"


@pytest.mark.parametrize("step", ["session", "boot", "challenge", "validate"])
async def test_an_unexpected_answer_is_a_value_error(step):
    async with chirp([], broken=f"/api/v1/{step}") as http:
        with pytest.raises(ValueError):
            await botcheck.approve(http, None)


def test_many_first_sessions_at_once_do_not_crash():
    """In its own process, because the crash kills Python and only the first engines cause it."""
    code = (
        "import asyncio\n"
        "from app.chirp import botcheck\n"
        "from tests.test_botcheck import chirp\n"
        "async def main():\n"
        "    await asyncio.gather(*[botcheck.approve(chirp([]), None) for _ in range(10)])\n"
        "asyncio.run(main())\n"
    )
    subprocess.run([sys.executable, "-c", code], timeout=30, check=True, capture_output=True)


def test_python_can_exit_with_an_open_session():
    code = (
        "import asyncio\n"
        "from app.chirp import botcheck\n"
        "from tests.test_botcheck import chirp\n"
        "approval = asyncio.run(botcheck.approve(chirp([]), None))\n"
    )
    subprocess.run([sys.executable, "-c", code], timeout=15, check=True)
