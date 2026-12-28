import asyncio

import httpx
import pytest

from tests.demo import create_demo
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

    def _start(hanging: str = "", client_limit: int = 10, **settings):
        fake = create_fake_chirp(client_limit=client_limit)
        app = create_demo(
            fake, lambda p: HangingTransport() if p.name == hanging else None, KEY, **settings
        )
        transport = httpx.ASGITransport(app, raise_app_exceptions=False)
        client = httpx.AsyncClient(transport=transport, base_url="http://api")
        clients.append(client)
        return client, fake

    yield _start
    for client in clients:
        await client.aclose()
