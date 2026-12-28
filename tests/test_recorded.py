"""Our decoder and parser on real answers from Chirp."""

import base64
import json
from pathlib import Path

from app.chirp.parse import parse_lookup, parse_posts
from app.chirp.wire import LOOKUP, SEARCH, Schema

RECORDED = json.loads(Path("tests/fixtures/recorded.json").read_text())
SCHEMA = Schema(RECORDED["messages"], RECORDED["date_offset"])


def answer(name: str, message: str) -> dict:
    return SCHEMA.decode(base64.b64decode(RECORDED[name]), message)


def test_real_lookup():
    items = parse_lookup(answer("lookup", LOOKUP))
    assert [(i.type, i.id, i.name) for i in items][:3] == [
        ("place", "159", "Tel Aviv"),
        ("hashtag", "37619", "techno"),
        ("hashtag", "60309", "tennis"),
    ]


def test_real_search():
    first, last = answer("first_page", SEARCH), answer("last_page", SEARCH)
    assert first["next_cursor"] and last["next_cursor"] == ""
    posts, total = parse_posts(first)
    assert len(posts) == 20 and total is None
    assert posts[0].id == "1024824"
    assert posts[0].author.name == "great_wildlife192"
    assert posts[0].place.name == "Dubai"
    assert posts[0].hashtags == ["tennis", "mountain"]
    assert posts[0].created_at.isoformat() == "2025-12-31T21:08:10+00:00"
