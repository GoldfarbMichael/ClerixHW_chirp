"""Keeps one approved session per proxy, and renews it before it runs out."""

import asyncio
import hashlib
import time
from dataclasses import dataclass

import httpx

from app.chirp.botcheck import Approval
from app.chirp.proxies import MAX_WAIT_SECONDS, Proxy
from app.chirp.wire import Schema

RENEW_EARLY_SECONDS = 20  # the same margin as Chirp's own page
CHECK_CALLS = 3  # what one bot check costs on the "client" limit


@dataclass
class Session:
    id: str  # safe to show in a cursor, unlike the token
    approval: Approval
    schema: Schema
    renew_at: float


class SessionStore:
    def __init__(self, bot_check, http: dict[str, httpx.AsyncClient]):
        self._bot_check = bot_check
        self._http = http
        self._sessions: dict[str, Session] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    async def get(self, proxy: Proxy) -> Session:
        # The lock stops parallel requests from each opening their own session.
        async with self._locks.setdefault(proxy.name, asyncio.Lock()):
            session = self._sessions.get(proxy.name)
            if session and time.monotonic() < session.renew_at:
                return session
            if proxy.is_resting:
                # Another request found it broken. Fail now, so a different proxy is tried.
                raise httpx.TransportError(f"{proxy.name} is resting")
            await _pay(proxy, is_new=session is None)
            token = session.approval.token if session else None
            try:
                approval = await self._bot_check.approve(self._http[proxy.name], token)
                schema = Schema.from_script(approval.script)
            except (httpx.HTTPError, ValueError) as e:
                self._sessions.pop(proxy.name, None)
                raise httpx.TransportError(f"{proxy.name}: no approved session") from e
            session = Session(
                id=hashlib.sha256(approval.token.encode()).hexdigest()[:10],
                approval=approval,
                schema=schema,
                renew_at=time.monotonic() + approval.ttl_seconds - RENEW_EARLY_SECONDS,
            )
            self._sessions[proxy.name] = session
            return session

    def has(self, proxy: Proxy, session_id: str) -> bool:
        session = self._sessions.get(proxy.name)
        return session is not None and session.id == session_id

    def forget(self, proxy: Proxy, session: Session) -> None:
        """Drop a rejected session, unless another request already replaced it."""
        if self.has(proxy, session.id):
            del self._sessions[proxy.name]


async def _pay(proxy: Proxy, is_new: bool) -> None:
    """Count the bot check on the proxy's limits before making its calls."""
    waits = [proxy.client.book(spaced=False) for _ in range(CHECK_CALLS)]
    if is_new:
        waits.append(proxy.ip.book())
    if max(waits) > MAX_WAIT_SECONDS:
        raise httpx.TransportError(f"{proxy.name} has no calls left for a bot check")
    await asyncio.sleep(max(waits))
