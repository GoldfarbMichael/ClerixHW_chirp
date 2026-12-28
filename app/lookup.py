"""Finds ids: text in, matching places, hashtags and people out."""

from app.cache import Cache
from app.chirp.client import ChirpClient
from app.chirp.parse import parse_lookup
from app.config import Settings
from app.models import LookupItem, LookupQuery

# Chirp cuts longer answers without saying so.
MOST_ITEMS, MOST_USERS = 8, 3


class LookupService:
    def __init__(self, chirp: ChirpClient, settings: Settings):
        self._chirp = chirp
        self._cache: Cache[list[LookupItem]] = Cache(settings.lookup_cache_seconds)

    async def run(self, query: LookupQuery) -> tuple[list[LookupItem], bool]:
        # Chirp ignores capitals but not extra spaces, so all these are the same lookup.
        text = " ".join(query.q.split()).lower()

        async def load() -> list[LookupItem]:
            return parse_lookup(await self._chirp.lookup(text))

        items, cached = self._from_shorter(text), True
        if items is None:
            items, cached = await self._cache.get(text, load)
        # One Chirp call returns every type, so filtering happens here.
        wanted = [item for item in items if not query.types or item.type in query.types]
        return wanted, cached

    def _from_shorter(self, text: str) -> list[LookupItem] | None:
        """Answer "ten" from a saved "te". Chirp only matches the start of a name, so a complete
        answer for "te" already holds every match for "ten"."""
        for end in range(len(text) - 1, 0, -1):
            saved = self._cache.peek(text[:end])
            if saved is not None and _is_complete(saved):
                return [item for item in saved if item.name.lower().startswith(text)]
        return None


def _is_complete(items: list[LookupItem]) -> bool:
    users = sum(item.type == "user" for item in items)
    return len(items) < MOST_ITEMS and users < MOST_USERS
