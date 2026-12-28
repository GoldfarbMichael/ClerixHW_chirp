"""The proxy pool: spreads requests, stays inside Chirp's limits and rests what fails."""

import asyncio
import time
from collections import deque
from collections.abc import Collection, Iterable

from app.errors import ChirpUnavailable, TooManyRequests

WINDOW_SECONDS = 61  # Chirp counts per 60 seconds; one more for requests that travel slowly
MAX_REST_SECONDS = 300
MAX_WAIT_SECONDS = 10


class Budget:
    """At most `limit` requests in any window, and at least `gap` seconds between them."""

    def __init__(self, limit: int, gap: float = 0.0):
        self._gap = gap
        self._times: deque[float] = deque(maxlen=limit)  # booked moments, some in the future

    @property
    def wait_seconds(self) -> float:
        return self._wait(self._gap)

    def _wait(self, gap: float) -> float:
        free = self._times[-1] + gap if self._times else 0.0
        if len(self._times) == self._times.maxlen:
            free = max(free, self._times[0] + WINDOW_SECONDS)
        return max(0.0, free - time.monotonic())

    @property
    def used(self) -> int:
        oldest = time.monotonic() - WINDOW_SECONDS
        return sum(t > oldest for t in self._times)

    def book(self, spaced: bool = True) -> float:
        """Reserve the next free moment and return how long to wait for it."""
        wait = self._wait(self._gap if spaced else 0.0)
        self._times.append(time.monotonic() + wait)
        return wait


class Proxy:
    """One way out to Chirp, with one session. A url of None means a direct connection.

    `ip` counts lookups and new sessions. `client` counts searches and the three calls of each
    bot check. Opening more sessions through the same proxy does not raise either limit.
    """

    def __init__(self, name: str, url: str | None, ip: Budget, client: Budget):
        self.name = name
        self.url = url
        self.ip = ip
        self.client = client
        self.resting_until = 0.0
        self.failures = 0

    @property
    def is_resting(self) -> bool:
        return self.resting_until > time.monotonic()

    def wait_seconds(self, kind: str) -> float:
        """How long until this proxy may send. `kind` is "ip" or "client"."""
        return max(getattr(self, kind).wait_seconds, self.resting_until - time.monotonic(), 0.0)


class ProxyPool:
    def __init__(self, proxies: Iterable[Proxy], rest_seconds: float):
        self.proxies = list(proxies)
        self._rest_seconds = rest_seconds

    def named(self, name: str) -> Proxy | None:
        return next((p for p in self.proxies if p.name == name), None)

    async def acquire(self, kind: str, avoid: Collection[Proxy] = (), only: Proxy | None = None):
        """Book a request on the proxy that is free soonest, and wait for its turn."""
        while True:
            candidates = [p for p in self.proxies if p not in avoid] or self.proxies
            if only:
                candidates = [only]
            proxy = min(candidates, key=lambda p: (p.wait_seconds(kind), getattr(p, kind).used))
            wait = proxy.wait_seconds(kind)
            if wait > MAX_WAIT_SECONDS:
                if proxy.is_resting:
                    raise ChirpUnavailable("The proxies are resting after errors.", wait)
                raise TooManyRequests("Chirp's limit is used up for now.", wait)
            getattr(proxy, kind).book()
            if wait:
                await asyncio.sleep(wait)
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
