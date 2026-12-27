"""Searches posts by ids and filters, one page at a time."""

import json

from pydantic import ValidationError

from app import cursor
from app.cache import Cache
from app.chirp.client import ChirpClient
from app.chirp.parse import parse_posts
from app.config import Settings
from app.errors import InvalidRequest
from app.models import Page, Post, SearchFilters, SearchQuery

Result = tuple[list[Post], Page]


class SearchService:
    def __init__(self, chirp: ChirpClient, settings: Settings):
        self._chirp = chirp
        # Pages of posts are big and expire quickly, so keep fewer of them than of lookups.
        self._cache: Cache[Result] = Cache(settings.search_cache_seconds, max_items=500)

    async def run(self, query: SearchQuery) -> tuple[Result, bool]:
        query, chirp_cursor = _resolve(query)
        params = query.model_dump(mode="json", exclude_defaults=True)

        async def load() -> Result:
            posts, following = parse_posts(await self._chirp.search(params, chirp_cursor))
            next_cursor = cursor.pack(params, following) if following else None
            return posts, Page(next_cursor=next_cursor, has_more=next_cursor is not None)

        key = json.dumps([params, chirp_cursor], sort_keys=True)
        return await self._cache.get(key, load)


def _resolve(query: SearchQuery) -> tuple[SearchQuery, str | None]:
    """Return the search to run and Chirp's position in it, unpacking our cursor if given."""
    chirp_cursor = None
    if query.cursor:
        if query.model_dump(exclude_defaults=True).keys() != {"cursor"}:
            raise InvalidRequest("cursor: send it alone, it already holds the ids and filters")
        params, chirp_cursor = cursor.unpack(query.cursor)
        try:
            query = SearchQuery.model_validate(params)
        except ValidationError:
            raise InvalidRequest("cursor: not a cursor this API created") from None
    if not query.model_dump(include=set(SearchFilters.model_fields), exclude_defaults=True):
        raise InvalidRequest("Send at least one id or filter")
    return query, chirp_cursor
