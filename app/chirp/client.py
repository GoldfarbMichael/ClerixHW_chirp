"""Sends requests to Chirp, with proxies, sessions and retries."""

from collections.abc import Callable
from typing import Any

import httpx

from app.chirp.proxies import Proxy, ProxyPool
from app.chirp.session import SessionStore
from app.config import Settings
from app.errors import ChirpError, ChirpUnavailable, CursorExpired

# GUESSES: these paths match tests/fake_chirp.py, not the real site.
# Correct them after exploring, then set ENDPOINTS_CONFIRMED to True. Until then the
# API refuses to start against the real Chirp, so guesses can't use up the key window.
ENDPOINTS_CONFIRMED = False
SESSION_PATH = "/api/session"
LOOKUP_PATH = "/api/suggest"
SEARCH_PATH = "/api/posts"

TransportFactory = Callable[[Proxy], httpx.AsyncBaseTransport]


def build_proxies(settings: Settings) -> list[Proxy]:
    rate = settings.rate_per_proxy
    if settings.is_fake:
        # Real proxies can't reach a local server, so imitate ten of them.
        return [Proxy(f"fake-{n}", None, rate) for n in range(1, 11)]
    urls = settings.proxy_urls()
    if not urls:
        return [Proxy("direct", None, rate)]
    return [Proxy(f"proxy-{n}", url, rate) for n, url in enumerate(urls, 1)]


class ChirpClient:
    def __init__(self, settings: Settings, transport_for: TransportFactory | None = None):
        key = settings.tester_key.get_secret_value()
        if not settings.is_fake:
            if not ENDPOINTS_CONFIRMED:
                raise RuntimeError(
                    "The Chirp endpoints in app/chirp/client.py are still guesses. "
                    "Use scripts/explore.py first."
                )
            if not key:
                raise RuntimeError("Set TESTER_KEY to your Chirp key.")
        self.pool = ProxyPool(build_proxies(settings), settings.proxy_rest_seconds)
        self._attempts = settings.max_retries + 1
        self._sessions = SessionStore(self._open_session)
        self._http = {
            proxy.name: httpx.AsyncClient(
                base_url=settings.chirp_base_url,
                headers={"x-tester": key or "fake-key"},
                timeout=settings.request_timeout_seconds,
                proxy=proxy.url,
                transport=transport_for(proxy) if transport_for else None,
                trust_env=False,
            )
            for proxy in self.pool.proxies
        }

    async def lookup(self, text: str) -> Any:
        return await self._get(LOOKUP_PATH, {"q": text})

    async def search(self, params: dict[str, Any], cursor: str | None) -> Any:
        return await self._get(SEARCH_PATH, params | ({"cursor": cursor} if cursor else {}))

    async def close(self) -> None:
        for http in self._http.values():
            await http.aclose()

    async def _get(self, path: str, params: dict[str, Any]) -> Any:
        """GET from Chirp. A blocked or broken proxy costs a retry through another one."""
        tried: list[Proxy] = []
        for _ in range(self._attempts):
            proxy = await self.pool.acquire(avoid=tried)
            tried.append(proxy)
            try:
                response = await self._send(proxy, path, params)
            except httpx.TransportError:
                self.pool.rest(proxy)
                continue
            if response.status_code == 429:
                self.pool.rest(proxy, _retry_after(response))
                continue
            if response.status_code >= 500:
                continue  # Chirp's own problem, so the proxy doesn't need a rest.
            self.pool.succeeded(proxy)
            return _read(response)
        raise ChirpUnavailable(f"Chirp did not answer after {self._attempts} attempts.", 5)

    async def _send(self, proxy: Proxy, path: str, params: dict[str, Any]) -> httpx.Response:
        """Send one request, opening a new session once if the token is rejected."""
        token = await self._sessions.get(proxy)
        response = await self._request(proxy, path, params, token)
        if response.status_code == 401:
            self._sessions.forget(proxy, token)
            token = await self._sessions.get(proxy)
            await self._take_turn(proxy)
            response = await self._request(proxy, path, params, token)
        return response

    async def _request(self, proxy: Proxy, path: str, params: dict, token: str) -> httpx.Response:
        headers = {"Authorization": f"Bearer {token}"}
        return await self._http[proxy.name].get(path, params=params, headers=headers)

    async def _take_turn(self, proxy: Proxy) -> None:
        """Wait for another turn on a proxy we already hold, unless it was put to rest."""
        if proxy.is_resting:
            # Another request found it broken. Fail now, so _get tries a different proxy.
            raise httpx.TransportError(f"{proxy.name} is resting")
        await proxy.take_turn()

    async def _open_session(self, proxy: Proxy) -> str:
        await self._take_turn(proxy)
        response = await self._http[proxy.name].post(SESSION_PATH)
        if response.status_code == 429 or response.status_code >= 500:
            # Handled by _get like any other failure of this proxy.
            raise httpx.TransportError(f"Session refused with {response.status_code}")
        try:
            return _read(response)["token"]
        except (KeyError, TypeError):
            raise ChirpError("Chirp did not return a session token.") from None


def _read(response: httpx.Response) -> Any:
    if response.status_code == 410:
        raise CursorExpired("This cursor no longer works. Start the search again.")
    if response.status_code != 200:
        raise ChirpError(f"Chirp answered with status {response.status_code}.")
    try:
        return response.json()
    except ValueError:
        raise ChirpError("Chirp sent something that is not JSON.") from None


def _retry_after(response: httpx.Response) -> float | None:
    try:
        return max(0.0, float(response.headers["Retry-After"]))
    except (KeyError, ValueError):
        return None
