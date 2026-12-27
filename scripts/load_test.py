"""Checks 20 lookups and 5 searches per second, every one different so the cache can't help.

    python -m scripts.load_test              in memory, against the fake Chirp
    python -m scripts.load_test --url http://127.0.0.1:8000      against a running server

It refuses to load a server that is connected to the real Chirp unless you add --live.
"""

import argparse
import asyncio
import statistics
import sys
import time

import httpx

from app.config import Settings
from app.main import create_app
from tests.fake_chirp import PEOPLE, PLACES, TAGS, create_fake_chirp

LOOKUPS, SEARCHES = 20, 5


def in_memory_api() -> httpx.AsyncBaseTransport:
    """Our API over a fake Chirp that answers in 0.3 s and allows 5 requests/s per IP."""
    fake = create_fake_chirp(per_ip_limit=5, delay=0.3)
    # 4 per second leaves room below the fake's limit, because requests don't land evenly.
    settings = Settings(_env_file=None, tester_key="", proxies="", rate_per_proxy=4)
    app = create_app(settings, lambda p: httpx.ASGITransport(fake, client=(p.name, 1)))
    return httpx.ASGITransport(app)


def search_params(n: int) -> dict:
    names = [list(d) for d in (PLACES, TAGS, PEOPLE)]
    place, tag, person = (ids[n // 3**i % 3] for i, ids in enumerate(names))
    return {"place_id": place, "hashtag_id": tag, "person_id": person, "limit": 1 + n % 50}


async def send(api, results, started, at, path, params):
    await asyncio.sleep(max(0, started + at - time.monotonic()))
    began = time.monotonic()
    try:
        status = (await api.get(path, params=params)).status_code
    except httpx.HTTPError as e:
        status = type(e).__name__
    results.append((status, began, time.monotonic()))


def report(name: str, target: int, results: list, seconds: int) -> bool:
    good = [r for r in results if r[0] == 200]
    failed = sorted({str(r[0]) for r in results if r[0] != 200})
    times = sorted(end - began for _, began, end in results)
    in_time = sum(took <= 2 for took in times)
    ok = len(good) == len(results) and in_time == len(results)
    print(
        f"{'PASS' if ok else 'FAIL'}  {name}: {len(good)}/{len(results)} ok at "
        f"{target}/s for {seconds}s, median {statistics.median(times):.2f}s, "
        f"slowest {times[-1]:.2f}s" + (f", errors: {', '.join(failed)}" if failed else "")
    )
    return ok


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", help="a running server, instead of the in-memory one")
    parser.add_argument("--seconds", type=int, default=20)
    parser.add_argument("--live", action="store_true", help="allow load on the real Chirp")
    args = parser.parse_args()

    where = {"base_url": args.url} if args.url else {
        "base_url": "http://api", "transport": in_memory_api()
    }
    async with httpx.AsyncClient(timeout=60, trust_env=False, **where) as api:
        health = (await api.get("/health")).json()["data"]
        if health["upstream"] != "fake" and not args.live:
            print("This server is connected to the real Chirp. Add --live to continue.")
            return 2
        lookups, searches, started = [], [], time.monotonic()
        run = int(time.time())  # makes lookups different between runs too
        jobs = [
            send(api, lookups, started, n / LOOKUPS, "/v1/lookup", {"q": f"paris {run} {n}"})
            for n in range(LOOKUPS * args.seconds)
        ] + [
            send(api, searches, started, n / SEARCHES, "/v1/search", search_params(n))
            for n in range(SEARCHES * args.seconds)
        ]
        await asyncio.gather(*jobs)
    passed = [
        report("lookup", LOOKUPS, lookups, args.seconds),
        report("search", SEARCHES, searches, args.seconds),
    ]
    return 0 if all(passed) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
