"""Sends one request to the real Chirp and saves the response, with the key removed.

    python -m scripts.explore / --name home             shows the request, sends nothing
    python -m scripts.explore / --name home --live      really sends it

THE FIRST --live REQUEST STARTS THE 3-HOUR KEY WINDOW.
"""

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import httpx

from app.config import Settings

CHIRP = "https://chirp.clerix.io"
SAVE_TO = Path("tests/fixtures/raw")
STARTED = Path(".key_started_at")
WINDOW_SECONDS = 3 * 60 * 60


def pairs(values: list[str]) -> list[tuple[str, str]]:
    return [tuple(v.split("=", 1)) if "=" in v else (v, "") for v in values]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("path", help="for example /api/something")
    parser.add_argument("--name", required=True, help="short name for the saved file")
    parser.add_argument("--method", default="GET")
    parser.add_argument("--param", action="append", default=[], metavar="NAME=VALUE")
    parser.add_argument("--header", action="append", default=[], metavar="NAME=VALUE")
    parser.add_argument("--json", help="a JSON body")
    parser.add_argument("--proxy", type=int, metavar="N", help="use proxy N (from 1)")
    parser.add_argument("--live", action="store_true", help="really send it")
    args = parser.parse_args()

    if not args.path.startswith("/") or args.path.startswith("//"):
        parser.error("path must start with a single /")
    settings = Settings()
    key = settings.tester_key.get_secret_value()
    proxies = settings.proxy_urls()
    if args.proxy is not None and not 1 <= args.proxy <= len(proxies):
        parser.error(f"--proxy must be between 1 and {len(proxies)}")
    body = json.loads(args.json) if args.json else None

    print(f"{args.method} {CHIRP}{args.path} {args.param or ''}")
    if not args.live:
        print("Not sent. Add --live to send it. The first one starts the 3-hour window.")
        return 0
    if not key:
        print("Set TESTER_KEY in .env first.")
        return 2
    if not STARTED.exists():
        STARTED.write_text(str(time.time()))

    began = time.monotonic()
    # Redirects are not followed, so the key is never sent to another site.
    with httpx.Client(
        base_url=CHIRP,
        proxy=proxies[args.proxy - 1] if args.proxy else None,
        timeout=20,
        trust_env=False,
    ) as http:
        response = http.request(
            args.method,
            args.path,
            params=pairs(args.param) or None,
            headers=pairs(args.header) + [("x-tester", key)],
            json=body,
        )
    took = time.monotonic() - began

    saved = {
        "sent_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "request": {
            "method": args.method,
            "path": args.path,
            "params": args.param,
            "headers": args.header,
            "json": body,
            "proxy": args.proxy,
        },
        "status": response.status_code,
        "seconds": round(took, 3),
        "headers": response.headers.multi_items(),
        "body": response.text,
    }
    SAVE_TO.mkdir(parents=True, exist_ok=True)
    file = SAVE_TO / f"{datetime.now():%H%M%S}-{Path(args.name).name}.json"
    text = json.dumps(saved, indent=2, ensure_ascii=False).replace(key, "REDACTED")
    file.write_text(text)

    left = WINDOW_SECONDS - (time.time() - float(STARTED.read_text()))
    print(f"{response.status_code} in {took:.2f}s, {len(response.content)} bytes, saved to {file}")
    print(f"Key window: about {max(0, left) / 60:.0f} minutes left")
    return 0


if __name__ == "__main__":
    sys.exit(main())
