"""Turns Chirp's answers into our models: keeps what is useful and drops the rest."""

from datetime import UTC, datetime
from typing import Any

from app.errors import ChirpError
from app.models import LookupItem, Place, Post, Ref


def parse_lookup(raw: dict[str, Any]) -> list[LookupItem]:
    try:
        return [
            LookupItem(
                type=item["type"],
                id=str(item["id"]),
                name=item["label"].removeprefix("#").removeprefix("@"),
                count=item.get("count"),
            )
            for item in raw["items"]
        ]
    except (AttributeError, KeyError, TypeError, ValueError) as e:
        raise ChirpError("Chirp's lookup answer has an unexpected format.") from e


def parse_posts(raw: dict[str, Any]) -> tuple[list[Post], int | None]:
    """Return the posts without duplicates, and how many match in total."""
    try:
        posts = {item["id"]: _post(item) for item in raw["items"]}
        # Chirp sometimes says 0 while sending posts. Unknown is better than wrong.
        total = raw.get("total") or (None if posts else 0)
    except (AttributeError, KeyError, TypeError, ValueError) as e:
        raise ChirpError("Chirp's search answer has an unexpected format.") from e
    return list(posts.values()), total


def _post(item: dict[str, Any]) -> Post:
    return Post(
        id=str(item["id"]),
        text=item["text"],
        created_at=datetime.fromtimestamp(item["created_at"], UTC),
        author=Ref(id=str(item["author"]["id"]), name=item["author"]["handle"]),
        place=_place(item.get("place")),
        hashtags=item.get("hashtags") or [],
        likes=item.get("likes"),
        replies=item.get("replies"),
        reposts=item.get("reposts"),
        impressions=item.get("impressions"),
    )


def _place(item: dict[str, Any] | None) -> Place | None:
    if not item:
        return None
    lat, lng = item.get("lat"), item.get("lng")
    if not lat and not lng:
        lat = lng = None  # 0, 0 is in the ocean: Chirp sent no real coordinates.
    return Place(id=str(item["id"]), name=item["name"], lat=lat, lng=lng)
