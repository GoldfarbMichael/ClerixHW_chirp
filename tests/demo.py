"""Our API on top of the fake Chirp, without any network. For trying it out:

uvicorn tests.demo:create_demo --factory --port 8000
"""

import httpx

from app.config import Settings
from app.main import create_app
from tests.fake_chirp import FakeBotCheck, create_fake_chirp

TEN_PROXIES = ",".join(f"10.0.0.{n}:80:user:password" for n in range(1, 11))


def create_demo(fake=None, transport_for=None, key: str = "demo-key", **settings):
    fake = fake or create_fake_chirp()

    def in_memory(proxy):
        # The fake sees "p1" to "p10" as the caller's IP address.
        special = transport_for(proxy) if transport_for else None
        return special or httpx.ASGITransport(fake, client=(proxy.name, 1))

    defaults = {"tester_key": key, "proxies": TEN_PROXIES}
    return create_app(Settings(_env_file=None, **defaults | settings), in_memory, FakeBotCheck)
