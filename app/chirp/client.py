"""Sends lookups and searches to Chirp, with proxies, sessions and retries."""

import logging
from collections.abc import Callable
from typing import Any, NamedTuple
from urllib.parse import quote

import httpx

from app.chirp import botcheck, browser, wire
from app.chirp.proxies import Budget, Proxy, ProxyPool
from app.chirp.session import Session, SessionStore
from app.config import Settings
from app.errors import ChirpError, ChirpUnavailable, CursorExpired

log = logging.getLogger(__name__)

BASE_URL = "https://chirp.clerix.io"
LOOKUP_PATH = "/api/v1/typeahead"
SEARCH_PATH = "/api/v1/search/posts"
# Chirp scores how much each request looks like a browser. For a low score it sends a fake answer
# with status 200. We saw 21 or less on fake answers, and 46 or more on real ones.
MIN_EDGE_SCORE = 35
FAKES_LAST_SECONDS = 60  # then the same session and cursor get real answers again

TransportFactory = Callable[[Proxy], httpx.AsyncBaseTransport]


class Position(NamedTuple):
    """Where a search continues. Chirp's cursor only works in the session that created it."""

    proxy: str
    session: str
    cursor: str


def build_proxies(settings: Settings) -> list[Proxy]:
    return [
        Proxy(
            f"p{n}",
            url,
            Budget(settings.ip_limit),
            Budget(settings.client_limit, settings.search_gap_seconds),
        )
        for n, url in enumerate(settings.proxy_urls() or [None], 1)
    ]


class ChirpClient:
    def __init__(
        self, settings: Settings, transport_for: TransportFactory | None = None, bot_check=botcheck
    ):
        key = settings.tester_key.get_secret_value()
        if bot_check is botcheck:
            if not botcheck.READY:
                raise RuntimeError("Write app/chirp/botcheck.py first, then set READY to True.")
            if not key:
                raise RuntimeError("Set TESTER_KEY to your Chirp key.")
        self.pool = ProxyPool(build_proxies(settings), settings.proxy_rest_seconds)
        self._attempts = settings.max_retries + 1
        self._bot_check = bot_check
        self._http = {
            proxy.name: httpx.AsyncClient(
                base_url=BASE_URL,
                headers={"x-tester": key, **browser.HEADERS},
                timeout=settings.request_timeout_seconds,
                transport=transport_for(proxy)
                if transport_for
                else browser.ChromeTransport(proxy.url, settings.request_timeout_seconds),
                trust_env=False,
            )
            for proxy in self.pool.proxies
        }
        self._sessions = SessionStore(bot_check, self._http)

    async def lookup(self, text: str) -> dict[str, Any]:
        path = f"{LOOKUP_PATH}?q={quote(text, safe='')}"
        answer, _ = await self._call("ip", "GET", path, wire.LOOKUP)
        return answer

    async def search(
        self, params: dict[str, Any], at: Position | None = None
    ) -> tuple[dict[str, Any], Position | None]:
        """Return one page, and the position of the next one."""
        body = params | ({"cursor": at.cursor} if at else {})
        answer, made_by = await self._call("client", "POST", SEARCH_PATH, wire.SEARCH, body, at)
        cursor = answer.get("next_cursor")
        return answer, Position(*made_by, cursor) if cursor else None

    async def close(self) -> None:
        for http in self._http.values():
            await http.aclose()

    async def _call(
        self,
        kind: str,
        method: str,
        path: str,
        message: str,
        body: dict[str, Any] | None = None,
        at: Position | None = None,
    ) -> tuple[dict[str, Any], tuple[str, str]]:
        """Call Chirp. A blocked or broken proxy, or a fake answer, costs a retry.

        The retry uses another proxy. A cursor only works on its own one, so its search can't
        escape fake answers and the user has to wait for them to end.
        """
        pinned = self.pool.named(at.proxy) if at else None
        tried: list[Proxy] = []
        for _ in range(self._attempts):
            if at and not (pinned and self._sessions.has(pinned, at.session)):
                raise CursorExpired("This cursor no longer works. Start the search again.")
            proxy = await self.pool.acquire(kind, avoid=tried, only=pinned)
            tried.append(proxy)
            try:
                session = await self._sessions.get(proxy)
                headers = self._bot_check.headers(session.approval, method, path)
                response = await self._http[proxy.name].request(
                    method, path, json=body, headers=headers
                )
            except httpx.TransportError:
                self.pool.rest(proxy)
                continue
            if response.status_code == 401:
                self._sessions.forget(proxy, session)
                continue
            if response.status_code in (403, 429):
                self.pool.rest(proxy, _seconds_to_wait(response))
                continue
            if response.status_code >= 500:
                continue  # Chirp's own problem, so the proxy doesn't need a rest.
            self.pool.succeeded(proxy)
            if response.status_code == 400 and at:
                # GUESS: we have not seen yet how Chirp rejects an old cursor.
                raise CursorExpired("Chirp rejected this cursor. Start the search again.")
            answer = _read(response, session, message)
            if _is_fake(response, answer):
                log.warning("Fake answer from Chirp through %s", proxy.name)
                if at:
                    raise ChirpUnavailable(
                        "Chirp sent a fake page. Send the same cursor again later.",
                        FAKES_LAST_SECONDS,
                    )
                continue  # The proxy itself works, so it doesn't need a rest.
            return answer, (proxy.name, session.id)
        raise ChirpUnavailable(f"Chirp gave no usable answer after {self._attempts} attempts.", 5)


def _read(response: httpx.Response, session: Session, message: str) -> dict[str, Any]:
    if response.status_code != 200:
        raise ChirpError(f"Chirp answered with status {response.status_code}.")
    try:
        if "protobuf" in response.headers.get("content-type", ""):
            return session.schema.decode(response.content, message)
        answer = response.json()
        if isinstance(answer, dict):
            return answer
    except (ValueError, KeyError, AttributeError, TypeError):
        pass
    raise ChirpError("Chirp sent an answer we could not read.")


def _is_fake(response: httpx.Response, answer: dict[str, Any]) -> bool:
    """Whether Chirp sent invented data. A fake can also be empty, so the score comes first."""
    try:
        if float(response.headers["x-edge-score"]) < MIN_EDGE_SCORE:
            return True
    except (KeyError, ValueError):
        pass  # No usable score. The ids below still show most fakes.
    items = answer.get("items")
    return isinstance(items, list) and any(
        isinstance(item, dict) and item.get("id") in (0, "0") for item in items
    )


def _seconds_to_wait(response: httpx.Response) -> float | None:
    for name in ("retry-after", "ratelimit-reset"):
        try:
            return max(0.0, float(response.headers[name]))
        except (KeyError, ValueError):
            continue
    return None
