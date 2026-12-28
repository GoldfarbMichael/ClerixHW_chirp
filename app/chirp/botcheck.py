"""Passes Chirp's bot check and signs requests.

The steps are those of `ensure()` and `raw()` in app.js (saved in tests/fixtures/raw/). The proof
of work, the proof and the signature come from a script that Chirp sends to each session. We run
that script in a JavaScript engine instead of translating it, because it looks generated.
"""

import asyncio
import threading
import time
import weakref
from collections import defaultdict
from dataclasses import dataclass
from itertools import count
from typing import Any

import httpx
from py_mini_racer import MiniRacer

READY = True

# What the script's device() returned in our own recorded browser. It needs a real browser to run.
DEVICE = {
    "platform": "MacIntel",
    "hw": 14,
    "mem": 16,
    "sw": 1512,
    "sh": 982,
    "dpr": 2,
    "tz": -120,
    "lang": "he-IL",
    "canvas": "fe050d6b359f3c6799783b190808a8c0bf789b7916f268c4b27021a01e091cb6",
    "webgl": "ANGLE (Apple, ANGLE Metal Renderer: Apple M4 Pro, Unspecified Version)",
    "fonts": "a63ea3fcf425430ed5d912ddfc40da1fe4c58f460531fddf8c9e2d79388ffb0f",
    "touch": 0,
}

# Token → its next x-seq. Kept outside Approval because a renewed session keeps its token, and
# Chirp's page keeps counting then too.
_counters: defaultdict[str, count] = defaultdict(lambda: count(1))

# Several JavaScript engines starting at the same moment can crash the whole Python process.
_one_at_a_time = threading.Lock()


@dataclass
class Approval:
    token: str  # the session token
    ttl_seconds: float  # how long the approval lasts (150 seconds in our recording)
    script: str  # the text of the session script; wire.py reads the field numbers from it
    state: Any = None  # the JavaScript engine, with the script loaded as S


async def approve(http: httpx.AsyncClient, token: str | None) -> Approval:
    """Get a session approved.

    `http` already goes through the right proxy and sends x-tester. If `token` is given, renew that
    session and keep its token, because cursors stop working when the token changes.
    Raises an httpx.HTTPError or a ValueError if it fails.
    """
    try:
        if token is None:
            response = await http.post("/api/v1/session")
            token = response.raise_for_status().json()["token"]
        own = {"x-session": token}
        script = (await http.get("/api/v1/boot", headers=own)).raise_for_status().text
        response = await http.get("/api/v1/challenge", headers=own)
        challenge = response.raise_for_status().json()
        nonce = challenge["nonce"]
        # In a thread, because half a second of computing would stop all other requests.
        js, pow_, proof = await asyncio.to_thread(solve, script, nonce, challenge["bits"])

        approval = Approval(token, 0, script, state=js)
        # Close the engine with its approval, and at exit: an open one stops Python from exiting.
        weakref.finalize(approval, js.close)
        path = "/api/v1/validate"
        body = {"nonce": nonce, "pow": pow_, "proof": proof, "device": DEVICE}
        response = await http.post(path, json=body, headers=headers(approval, "POST", path))
        approval.ttl_seconds = response.raise_for_status().json()["ttlMs"] / 1000
        return approval
    except httpx.HTTPError:
        raise
    except Exception as e:  # a missing field, or an error inside the script
        raise ValueError("The bot check gave something unexpected.") from e


def headers(approval: Approval, method: str, path: str) -> dict[str, str]:
    """The headers one request needs, including x-session. `path` includes the ?query."""
    js, token = approval.state, approval.token
    ts, seq = str(int(time.time() * 1000)), str(next(_counters[token]))
    signed = {
        "x-session": token,
        "x-ts": ts,
        "x-seq": seq,
        "x-sig": js.call("S.sign", method, path, ts, seq, token),
    }
    if edge := js.eval("S.edge"):
        signed["x-edge-key"] = edge
    return signed


def solve(script: str, nonce: str, bits: int) -> tuple[MiniRacer, int, str]:
    """Load the session script, and get its answers to the challenge."""
    with _one_at_a_time:
        js = MiniRacer()
    try:
        js.eval(f"var S = {script}; 0")
        pow_ = js.call("S.pow", nonce, bits)
        return js, pow_, js.call("S.proof", nonce, pow_, DEVICE)
    except Exception:
        js.close()
        raise
