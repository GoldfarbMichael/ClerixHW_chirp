"""An offline Chirp that behaves like the one we recorded: same paths, fields, limits and paging.

INVENTED parts: the data, and a bot check that only makes the same number of calls.
"""

import asyncio
import base64
import json
import random
import struct
import time
from collections import Counter, defaultdict, deque

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response

from app.chirp.botcheck import Approval

PLACES = {159: "Tel Aviv", 129: "Tokyo", 158: "Dubai"}
TAGS = {60309: "tennis", 34717: "tea", 50001: "coffee"}
USERS = {31: "tiny_recycling42", 32: "tiny_anime60", 33: "tiny_craftbeer92", 34: "tiny_desert290"}
MOST_ITEMS, MOST_USERS = 8, 3  # results in one lookup
HONEST = 8  # searches and bot-check calls per minute; the ones above it get fake answers
PAGE, LAST = 20, 100  # posts per page, and where paging stops
FIELDS = {
    "Resp": {"items": "M:Post*", "next_cursor": "s", "total": "i", "took_ms": "i", "link": "s"},
    "Post": {
        "id": "i", "author": "M:Author", "text": "s", "hashtags": "S", "created_at": "t",
        "place": "M:Place", "likes": "i", "replies": "i", "reposts": "i", "impressions": "i",
        "trace": "s", "rank": "f",
    },
    "Author": {"id": "i", "handle": "s"},
    "Place": {"id": "i", "name": "s", "lat": "f", "lng": "f"},
    "TA": {"items": "M:Item*"},
    "Item": {"type": "s", "id": "a", "label": "s", "count": "i"},
}  # fmt: skip


def _post(n: int) -> dict:
    place = list(PLACES)[n % 3]
    tag = list(TAGS.values())[n // 3 % 3]
    return {
        "id": 1_000_000 + n,
        "author": {"id": n % 7, "handle": f"user_{n % 7}"},
        "text": f"Café number {n} #{tag}",
        "hashtags": [tag],
        "created_at": 1_767_215_290 - n * 60,
        "place": None if n % 5 == 4 else {"id": place, "name": PLACES[place], "lat": 0.0, "lng": 0.0},
        "likes": n, "replies": 0, "reposts": 1, "impressions": 9, "trace": "x", "rank": 0.5,
    }  # fmt: skip


POSTS = [_post(n) for n in range(1500)]


def _varint(n: int) -> bytes:
    out = bytearray()
    while n > 127:
        out.append(n & 127 | 128)
        n >>= 7
    return bytes([*out, n])


class Numbering:
    """The field numbers and date offset of one session, as on the real site."""

    def __init__(self, seed: int):
        rng = random.Random(seed)
        self.offset = rng.randint(1_400_000_000, 1_500_000_000)
        self.numbers = {
            m: dict(zip(fields, rng.sample(range(1, 40), len(fields)), strict=True))
            for m, fields in FIELDS.items()
        }

    def script(self) -> str:
        table = {
            m: {str(self.numbers[m][name]): [name, kind] for name, kind in fields.items()}
            for m, fields in FIELDS.items()
        }
        return f'var PL={json.dumps(table, separators=(",", ":"))},PK="x",PT={self.offset};'

    def encode(self, message: str, value: dict) -> bytes:
        out = b""
        for name, kind in FIELDS[message].items():
            values = value.get(name)
            for v in values if isinstance(values, list) else [values]:
                if v is None:
                    continue
                tag = self.numbers[message][name] << 3
                if kind.startswith("M:"):
                    v = self.encode(kind[2:].rstrip("*"), v)
                if isinstance(v, float):
                    out += _varint(tag | 1) + struct.pack("<d", v)
                elif isinstance(v, int):
                    if kind == "t":
                        v -= self.offset
                        v = v * 2 if v >= 0 else -v * 2 - 1
                    out += _varint(tag) + _varint(v)
                else:
                    raw = v.encode() if isinstance(v, str) else v
                    out += _varint(tag | 2) + _varint(len(raw)) + raw
        return out


def create_fake_chirp(ip_limit: int = 90, client_limit: int = 10, delay: float = 0.0) -> FastAPI:
    app = FastAPI()
    app.state.calls = Counter()  # requests per path
    app.state.sessions = {}  # token → its Numbering
    app.state.down = set()  # IP addresses that always fail
    app.state.limits = {}  # a different IP limit for some addresses
    app.state.bodies = []  # what searches asked for
    app.state.texts = []  # what lookups asked for
    app.state.fakes = []  # the next answers are fake: "zeros", "empty" or "no score"
    recent: dict[str, deque[float]] = defaultdict(deque)

    @app.middleware("http")
    async def rules(request: Request, call_next):
        ip, path = request.client.host, request.url.path
        token = request.headers.get("x-session", "")
        app.state.calls[path] += 1
        if delay:
            await asyncio.sleep(delay)
        if ip in app.state.down:
            return JSONResponse({}, 503)
        is_python = "python" in request.headers.get("user-agent", "")
        if "x-tester" not in request.headers or is_python:
            return JSONResponse({}, 403)
        if path != "/api/v1/session" and token not in app.state.sessions:
            return JSONResponse({}, 401)
        by_ip = path in ("/api/v1/session", "/api/v1/typeahead")
        limit = app.state.limits.get(ip, ip_limit) if by_ip else client_limit
        times, now = recent[f"{ip} {by_ip}"], time.monotonic()
        while times and times[0] <= now - 60:
            times.popleft()
        if len(times) >= limit:
            wait = str(int(times[0] + 61 - now))
            return JSONResponse({}, 429, {"ratelimit-reset": wait})
        times.append(now)
        request.state.fake = "empty" if not by_ip and len(times) > HONEST else None
        return await call_next(request)

    @app.post("/api/v1/session", status_code=201)
    async def session():
        token = f"{random.getrandbits(64):016x}"
        app.state.sessions[token] = Numbering(0)
        return {"token": token}

    @app.get("/api/v1/boot")
    async def boot(request: Request):
        numbering = Numbering(random.getrandbits(32))
        app.state.sessions[request.headers["x-session"]] = numbering
        return PlainTextResponse(numbering.script())

    @app.get("/api/v1/challenge")
    async def challenge():
        return {}

    @app.post("/api/v1/validate")
    async def validate():
        return {"ttlMs": 150_000}

    def answer(request: Request, message: str, value: dict) -> Response:
        numbering = app.state.sessions[request.headers["x-session"]]
        fake = app.state.fakes.pop(0) if app.state.fakes else request.state.fake
        if fake:
            nothing = {"id": 0, "created_at": 0, "text": "", "author": {"id": 0, "handle": ""}}
            if message == "TA":
                nothing = {"type": "place", "id": 0, "label": ""}
            value = {"items": [] if fake == "empty" else [nothing] * 5, "next_cursor": ""}
        headers = {} if fake == "no score" else {"x-edge-score": "21" if fake else "46"}
        data = numbering.encode(message, value)
        return Response(data, media_type="application/x-protobuf", headers=headers)

    @app.get("/api/v1/typeahead")
    async def typeahead(request: Request, q: str):
        app.state.texts.append(q)
        items = [("place", i, name) for i, name in PLACES.items()]
        items += [("hashtag", i, f"#{name}") for i, name in TAGS.items()]
        items += [("user", i, f"@{name}") for i, name in USERS.items()]
        match = [i for i in items if i[2].lower().lstrip("#@").startswith(q.lower())]
        people = [i for i in match if i[0] == "user"][:MOST_USERS]
        found = ([i for i in match if i[0] != "user"] + people)[:MOST_ITEMS]
        keys = ("type", "id", "label")
        return answer(request, "TA", {"items": [dict(zip(keys, i), count=3) for i in found]})

    @app.post("/api/v1/search/posts")
    async def search(request: Request):
        body = await request.json()
        app.state.bodies.append(body)
        if not body.keys() & {"place_id", "hashtag_id", "q"}:
            return JSONResponse({"error": "bad_request"}, 400)
        found = [
            p
            for p in POSTS
            if body.get("place_id") in (None, (p["place"] or {}).get("id"))
            and ("hashtag_id" not in body or TAGS.get(body["hashtag_id"]) in p["hashtags"])
            and body.get("q", "").split(" ")[0].lower() in p["text"].lower()
            and p["likes"] >= body.get("min_likes", 0)
            and body.get("since", 0) <= p["created_at"] <= body.get("until", 2**40)
        ]
        mine, start = request.headers["x-session"][:8], 0
        if "cursor" in body:
            position = json.loads(base64.b64decode(body["cursor"]))
            if position["s"] != mine:
                return JSONResponse({}, 400)
            start = position["o"]
        end = start + PAGE
        cursor = json.dumps({"o": end, "s": mine}).encode()
        more = end < min(LAST, len(found))
        return answer(request, "Resp", {
            "items": found[start:end],
            "next_cursor": base64.b64encode(cursor).decode() if more else "",
            "total": 0,
            "took_ms": 5,
            "link": "/api/v1/export",
        })  # fmt: skip

    return app


class FakeBotCheck:
    """Makes the same calls as the real bot check, without the check itself."""

    @staticmethod
    async def approve(http: httpx.AsyncClient, token: str | None) -> Approval:
        if token is None:
            token = (await http.post("/api/v1/session")).raise_for_status().json()["token"]
        own = {"x-session": token}
        script = (await http.get("/api/v1/boot", headers=own)).raise_for_status().text
        (await http.get("/api/v1/challenge", headers=own)).raise_for_status()
        done = (await http.post("/api/v1/validate", headers=own)).raise_for_status()
        return Approval(token, done.json()["ttlMs"] / 1000, script)

    @staticmethod
    def headers(approval: Approval, method: str, path: str) -> dict[str, str]:
        return {"x-session": approval.token}
