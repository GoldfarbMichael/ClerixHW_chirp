import asyncio

import httpx
import pytest

from app.config import Settings
from app.main import create_app
from tests.fake_chirp import create_fake_chirp

KEY = "secret-test-key"


class HangingTransport(httpx.AsyncBaseTransport):
    """A dead proxy: no answer at all until the timeout, shortened here to 0.2 seconds."""

    async def handle_async_request(self, request):
        await asyncio.sleep(0.2)
        raise httpx.ConnectTimeout("no answer")


@pytest.fixture
async def start():
    """Start our API on top of a fake Chirp, in memory. Returns (client, fake)."""
    clients = []

    def _start(per_ip_limit: int = 0, delay: float = 0.0, hanging: str = "", **settings):
        fake = create_fake_chirp(per_ip_limit, delay)

        def transport_for(proxy):
            if proxy.name == hanging:
                return HangingTransport()
            # The fake sees the proxy's name as the caller's IP address.
            return httpx.ASGITransport(fake, client=(proxy.name, 1))

        defaults = {"tester_key": KEY, "proxies": "", "rate_per_proxy": 1000}
        app = create_app(Settings(_env_file=None, **defaults | settings), transport_for)
        transport = httpx.ASGITransport(app, raise_app_exceptions=False)
        client = httpx.AsyncClient(transport=transport, base_url="http://api")
        clients.append(client)
        return client, fake

    yield _start
    for client in clients:
        await client.aclose()
