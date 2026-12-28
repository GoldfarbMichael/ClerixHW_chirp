"""Searches posts by ids and filters, one page at a time."""

import json

from pydantic import ValidationError

from app import cursor
from app.cache import Cache
from app.chirp.client import ChirpClient, Position
from app.chirp.parse import parse_posts
from app.config import Settings
from app.errors import InvalidRequest
from app.models import Page, Post, SearchQuery

Result = tuple[list[Post], Page]
NEEDS_ONE_OF = {"place_id", "hashtag_id", "q"}  # Chirp refuses a search without any


class SearchService:
    def __init__(self, chirp: ChirpClient, settings: Settings):
        self._chirp = chirp
        # Pages of posts are big and expire quickly, so keep fewer of them than of lookups.
        self._cache: Cache[Result] = Cache(settings.search_cache_seconds, max_items=500)

    async def run(self, query: SearchQuery) -> tuple[Result, bool]:
        query, at = _resolve(query)
        params = query.model_dump(exclude_defaults=True)

        async def load() -> Result:
            # Chirp expects its ids as numbers.
            body = {k: int(v) if k.endswith("_id") else v for k, v in params.items()}
            raw, following = await self._chirp.search(body, at)
            posts, total = parse_posts(raw)
            next_cursor = cursor.pack(params, following) if following else None
            return posts, Page(next_cursor=next_cursor, has_more=bool(next_cursor), total=total)

        return await self._cache.get(json.dumps([params, at], sort_keys=True), load)


def _resolve(query: SearchQuery) -> tuple[SearchQuery, Position | None]:
    """Return the search to run and its position, unpacking our cursor if one was sent."""
    at = None
    if query.cursor:
        if query.model_dump(exclude_defaults=True).keys() != {"cursor"}:
            raise InvalidRequest("cursor: send it alone, it already holds the ids and filters")
        params, at = cursor.unpack(query.cursor)
        try:
            query = SearchQuery.model_validate(params)
        except ValidationError:
            raise InvalidRequest("cursor: not a cursor this API created") from None
    if not query.model_dump(include=NEEDS_ONE_OF, exclude_defaults=True):
        raise InvalidRequest("Send at least one of place_id, hashtag_id or q")
    if query.since and query.until and query.since > query.until:
        raise InvalidRequest("since: must not be later than until")
    return query, at
