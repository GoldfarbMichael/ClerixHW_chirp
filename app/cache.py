"""A small in-memory cache that forgets answers after a set time."""

import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable


class Cache[T]:
    def __init__(self, seconds: float, max_items: int = 5000):
        self._seconds = seconds
        self._max_items = max_items
        self._saved: OrderedDict[str, tuple[float, T]] = OrderedDict()

    def peek(self, key: str) -> T | None:
        """Return the value if it is saved and still fresh."""
        saved = self._saved.get(key)
        return saved[1] if saved and saved[0] > time.monotonic() else None

    async def get(self, key: str, load: Callable[[], Awaitable[T]]) -> tuple[T, bool]:
        """Return the value and whether it was already saved. Failures are never saved."""
        saved = self._saved.get(key)
        if saved and saved[0] > time.monotonic():
            return saved[1], True
        value = await load()
        self._saved[key] = (time.monotonic() + self._seconds, value)
        self._saved.move_to_end(key)
        if len(self._saved) > self._max_items:
            self._saved.popitem(last=False)  # the oldest one
        return value, False
