"""The proxy pool: spreads requests, paces each proxy and rests the ones that fail."""

import asyncio
import time
from collections.abc import Collection, Iterable

from app.errors import ChirpUnavailable, TooManyRequests

MAX_REST_SECONDS = 300
MAX_WAIT_SECONDS = 10


class Proxy:
    """One way out to Chirp. A url of None means a direct connection."""

    def __init__(self, name: str, url: str | None, rate: float):
        self.name = name
        self.url = url
        self._interval = 1 / rate
        self._next_turn = 0.0
        self.resting_until = 0.0
        self.failures = 0

    @property
    def is_resting(self) -> bool:
        return self.resting_until > time.monotonic()

    @property
    def wait_seconds(self) -> float:
        """How long until this proxy may send its next request."""
        return max(0.0, self._next_turn - time.monotonic(), self.resting_until - time.monotonic())

    async def take_turn(self) -> None:
        """Book the next free moment on this proxy, then wait for it."""
        wait = self.wait_seconds
        self._next_turn = time.monotonic() + wait + self._interval
        if wait:
            await asyncio.sleep(wait)


class ProxyPool:
    def __init__(self, proxies: Iterable[Proxy], rest_seconds: float):
        self.proxies = list(proxies)
        self._rest_seconds = rest_seconds

    async def acquire(self, avoid: Collection[Proxy] = ()) -> Proxy:
        """Return the proxy that is free soonest, preferring ones not in `avoid`."""
        while True:
            candidates = [p for p in self.proxies if p not in avoid] or self.proxies
            proxy = min(candidates, key=lambda p: p.wait_seconds)
            wait = proxy.wait_seconds
            if wait > MAX_WAIT_SECONDS:
                if proxy.is_resting:
                    raise ChirpUnavailable("Every proxy is resting after errors.", wait)
                raise TooManyRequests("Every proxy is busy.", wait)
            await proxy.take_turn()
            # Another request may have put this proxy to rest while we waited.
            if not proxy.is_resting:
                return proxy

    def rest(self, proxy: Proxy, seconds: float | None = None) -> None:
        """Set a proxy aside. Repeated failures double the time."""
        if not proxy.is_resting:
            proxy.failures += 1
        if seconds is None:
            seconds = self._rest_seconds * 2 ** min(proxy.failures - 1, 10)
        until = time.monotonic() + min(seconds, MAX_REST_SECONDS)
        proxy.resting_until = max(proxy.resting_until, until)

    def succeeded(self, proxy: Proxy) -> None:
        proxy.failures = 0
