"""Checks 20 lookups and 5 searches per second, every one different so the cache can't help.

    python -m scripts.load_test                      in memory, against the fake Chirp
    python -m scripts.load_test --url http://127.0.0.1:8000 --live      the real thing

With --url the requests reach the real Chirp and use up its limits, so it also needs --live.
"""

import argparse
import asyncio
import statistics
import sys
import time

import httpx

from tests.demo import create_demo
from tests.fake_chirp import PLACES, create_fake_chirp

LOOKUPS, SEARCHES = 20, 5


def in_memory_api() -> httpx.AsyncBaseTransport:
    """Our API over a fake Chirp that has the real limits and answers in 0.3 seconds."""
    return httpx.ASGITransport(create_demo(create_fake_chirp(delay=0.3)))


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
    if args.url and not args.live:
        parser.error("--url sends real load to Chirp. Add --live to continue.")

    where = {"base_url": args.url} if args.url else {
        "base_url": "http://api", "transport": in_memory_api()
    }
    async with httpx.AsyncClient(timeout=60, trust_env=False, **where) as api:
        lookups, searches, started = [], [], time.monotonic()
        run = int(time.time())  # makes lookups different between runs too, and none starts with another
        jobs = [
            send(api, lookups, started, n / LOOKUPS, "/v1/lookup", {"q": f"{n:04} {run}"})
            for n in range(LOOKUPS * args.seconds)
        ] + [
            send(api, searches, started, n / SEARCHES, "/v1/search",
                 {"place_id": list(PLACES)[n % 3], "q": f"number {run} {n}"})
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
