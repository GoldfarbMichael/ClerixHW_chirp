"""Finds ids: text in, matching places, hashtags and people out."""

from app.cache import Cache
from app.chirp.client import ChirpClient
from app.chirp.parse import parse_lookup
from app.config import Settings
from app.models import LookupItem, LookupQuery


class LookupService:
    def __init__(self, chirp: ChirpClient, settings: Settings):
        self._chirp = chirp
        self._cache: Cache[list[LookupItem]] = Cache(settings.lookup_cache_seconds)

    async def run(self, query: LookupQuery) -> tuple[list[LookupItem], bool]:
        text = " ".join(query.q.split()) # make a single space only. so we cache once e.g. "new york" "new   york" will be the same

        async def load() -> list[LookupItem]:
            return parse_lookup(await self._chirp.lookup(text))

        # GUESS: one Chirp call returns every type, so filtering happens here.
        items, cached = await self._cache.get(text, load)
        wanted = [item for item in items if not query.types or item.type in query.types]
        return wanted, cached
