"""One Chirp session (a temporary token) per proxy.

GUESS: we don't know yet whether Chirp uses tokens. If it only needs the key,
delete this file and the session handling in client.py.
"""

import asyncio
from collections.abc import Awaitable, Callable

from app.chirp.proxies import Proxy

OpenSession = Callable[[Proxy], Awaitable[str]]


class SessionStore:
    def __init__(self, open_session: OpenSession):
        self._open = open_session
        self._tokens: dict[str, str] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    async def get(self, proxy: Proxy) -> str:
        # The lock stops parallel requests from each opening their own session.
        async with self._locks.setdefault(proxy.name, asyncio.Lock()):
            if proxy.name not in self._tokens:
                self._tokens[proxy.name] = await self._open(proxy)
            return self._tokens[proxy.name]

    def forget(self, proxy: Proxy, token: str) -> None:
        """Drop a rejected token, unless another request already replaced it."""
        if self._tokens.get(proxy.name) == token:
            del self._tokens[proxy.name]
