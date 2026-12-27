"""Turns raw Chirp responses into our models. The only file that knows Chirp's field names.

GUESS: the field names match tests/fake_chirp.py until we have seen real responses.
"""

from datetime import UTC, datetime
from typing import Any

from app.errors import ChirpError
from app.models import LookupItem, Post, Ref


def parse_lookup(raw: Any) -> list[LookupItem]:
    try:
        return [
            LookupItem(type=item["kind"], id=str(item["id"]), name=item["label"])
            for item in raw["items"]
        ]
    except (KeyError, TypeError, ValueError) as e:
        raise ChirpError("Chirp's lookup response has an unexpected format.") from e


def parse_posts(raw: Any) -> tuple[list[Post], str | None]:
    """Return the posts without duplicates, and Chirp's own cursor for the next page."""
    try:
        posts = {str(item["pid"]): _post(item) for item in raw["posts"]}
        cursor = raw.get("next")
    except (AttributeError, KeyError, TypeError, ValueError) as e:
        raise ChirpError("Chirp's search response has an unexpected format.") from e
    return list(posts.values()), None if cursor is None else str(cursor)


def _post(item: dict[str, Any]) -> Post:
    return Post(
        id=str(item["pid"]),
        text=item["txt"],
        created_at=datetime.fromtimestamp(item["ts"], UTC),
        author=_ref(item["user"]),
        place=_ref(item.get("place")),
        hashtags=[_ref(tag) for tag in item.get("tags") or []],
        media=item.get("media"),
    )


def _ref(item: dict[str, Any] | None) -> Ref | None:
    return Ref(id=str(item["id"]), name=item["label"]) if item else None
