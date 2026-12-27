"""A made-up Chirp for testing offline.

Everything here is INVENTED: paths, field names, tokens, limits and paging. It says nothing
about the real site. Once we have real responses, change it to behave like them.

Run it alone with: uvicorn tests.fake_chirp:create_fake_chirp --factory --port 9000
"""

import asyncio
import time
from collections import Counter, defaultdict

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

PLACES = {"42": "Paris", "77": "Paris, Texas", "90": "Haifa"}
TAGS = {"981": "paris", "982": "coffee", "983": "rain"}
PEOPLE = {"15": "Dana Paris", "22": "Noam", "31": "Lee"}
KINDS = {"place": PLACES, "hashtag": TAGS, "person": PEOPLE}


def _ref(names: dict[str, str], n: int) -> dict:
    key = list(names)[n % len(names)]
    return {"id": int(key), "label": names[key]}


POSTS = [
    {
        "pid": 1000 - n,
        "txt": f"Post number {n}",
        "ts": 1798365600 - n * 60,
        "user": _ref(PEOPLE, n // 3),
        "place": _ref(PLACES, n),
        "tags": [_ref(TAGS, n // 9)],
        "media": ("photo", "video", None, None)[n % 4],
        "_trk": f"x{n}",
        "ui_v": 3,
    }
    for n in range(180)
]


def create_fake_chirp(per_ip_limit: int = 0, delay: float = 0.0) -> FastAPI:
    """per_ip_limit is requests per second for each IP address. 0 means no limit."""
    app = FastAPI()
    app.state.calls = Counter()  # requests per path
    app.state.tokens = set()
    app.state.down = set()  # IP addresses that always fail
    app.state.limits = {}  # a different limit for some IP addresses
    recent: dict[str, list[float]] = defaultdict(list)

    @app.middleware("http")
    async def rules(request: Request, call_next):
        ip, path = request.client.host, request.url.path
        app.state.calls[path] += 1
        if delay:
            await asyncio.sleep(delay)
        if ip in app.state.down:
            return JSONResponse({"err": "down"}, 503)
        if "x-tester" not in request.headers:
            return JSONResponse({"err": "no key"}, 403)
        limit = app.state.limits.get(ip, per_ip_limit)
        if limit:
            now = time.monotonic()
            recent[ip] = [t for t in recent[ip] if t > now - 1]
            if len(recent[ip]) >= limit:
                return JSONResponse({"err": "slow down"}, 429, {"Retry-After": "1"})
            recent[ip].append(now)
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        if path != "/api/session" and token not in app.state.tokens:
            return JSONResponse({"err": "bad token"}, 401)
        return await call_next(request)

    @app.post("/api/session")
    async def session(request: Request):
        token = f"{request.client.host}-{app.state.calls['/api/session']}"
        app.state.tokens.add(token)
        return {"token": token, "_trk": "s1"}

    @app.get("/api/suggest")
    async def suggest(q: str):
        word = q.split()[0].lower()
        return {
            "items": [
                {"kind": kind, "id": int(key), "label": name, "_trk": "l1"}
                for kind, names in KINDS.items()
                for key, name in names.items()
                if word in name.lower()
            ]
        }

    @app.get("/api/posts")
    async def posts(request: Request):
        q = request.query_params
        places, tags, people = (set(q.getlist(f"{k}_id")) for k in KINDS)
        found = [
            p
            for p in POSTS
            if (not places or str(p["place"]["id"]) in places)
            and (not tags or any(str(t["id"]) in tags for t in p["tags"]))
            and (not people or str(p["user"]["id"]) in people)
            and (not q.get("media") or p["media"] == q["media"])
        ]
        if q.get("cursor") == "expired":
            return JSONResponse({"err": "cursor gone"}, 410)
        start, size = int(q.get("cursor", 0)), int(q.get("limit", 20))
        more = start + size < len(found)
        return {"posts": found[start : start + size], "next": start + size if more else None}

    return app
