import asyncio

import pytest

from app.chirp import client
from app.chirp.proxies import Proxy, ProxyPool
from app.config import Settings, parse_proxy
from app.errors import TooManyRequests
from app.main import create_app


async def test_a_broken_proxy_costs_a_retry_not_a_failure(start):
    api, fake = start()
    fake.state.down = {"fake-1", "fake-2"}
    for n in range(20):
        assert (await api.get(f"/v1/lookup?q=paris {n}")).status_code == 200


async def test_requests_do_not_wait_for_a_hanging_proxy(start):
    api, _ = start(hanging="fake-1")
    async with asyncio.timeout(2):  # its rest alone takes 5 seconds
        replies = await asyncio.gather(*[api.get(f"/v1/lookup?q=paris {n}") for n in range(40)])
    assert {r.status_code for r in replies} == {200}


async def test_a_limited_proxy_rests(start):
    api, fake = start()
    fake.state.limits = {"fake-1": 1}  # opening a session already uses this one up
    replies = await asyncio.gather(*[api.get(f"/v1/lookup?q=paris {n}") for n in range(15)])
    assert [r.status_code for r in replies] == [200] * 15
    assert (await api.get("/health")).json()["data"]["proxies_resting"] == 1


async def test_a_rejected_token_opens_a_new_session(start):
    api, fake = start()
    await asyncio.gather(*[api.get(f"/v1/lookup?q=paris {n}") for n in range(30)])
    fake.state.tokens.clear()
    assert (await api.get("/v1/lookup?q=again")).status_code == 200


async def test_chirp_down_gives_503(start):
    api, fake = start()
    fake.state.down = {f"fake-{n}" for n in range(1, 11)}
    response = await api.get("/v1/search?place_id=42")
    assert response.status_code == 503
    assert response.json()["error"]["retryable"] is True
    assert int(response.headers["Retry-After"]) > 0


async def test_too_long_a_wait_gives_429():
    pool = ProxyPool([Proxy("a", None, rate=0.05)], rest_seconds=1)  # one turn per 20 seconds
    await pool.acquire()
    with pytest.raises(TooManyRequests) as e:
        await pool.acquire()
    assert e.value.status == 429
    assert e.value.retry_after == pytest.approx(20, abs=0.5)


async def test_pool_paces_each_proxy():
    pool = ProxyPool([Proxy("a", None, rate=20), Proxy("b", None, rate=20)], rest_seconds=1)
    began = asyncio.get_running_loop().time()
    used = [p.name for p in await asyncio.gather(*[pool.acquire() for _ in range(10)])]
    assert used.count("a") == used.count("b") == 5
    # Five turns each at 20 per second: the last one starts after 0.2 seconds.
    assert asyncio.get_running_loop().time() - began == pytest.approx(0.2, abs=0.08)


def test_repeated_failures_rest_longer():
    proxy = Proxy("a", None, rate=1)
    pool = ProxyPool([proxy], rest_seconds=5)
    pool.rest(proxy)
    assert proxy.wait_seconds == pytest.approx(5, abs=0.1)
    proxy.resting_until = 0
    pool.rest(proxy)
    assert proxy.wait_seconds == pytest.approx(10, abs=0.1)


def test_proxy_format():
    assert parse_proxy("1.2.3.4:80:user:p@ss:word") == "http://user:p%40ss%3Aword@1.2.3.4:80"
    with pytest.raises(ValueError) as e:
        parse_proxy("1.2.3.4:80:hunter2")
    assert "hunter2" not in str(e.value)


def test_guessed_endpoints_never_reach_the_real_chirp():
    assert client.ENDPOINTS_CONFIRMED is False, "Confirmed now? Then delete this test."
    live = Settings(_env_file=None, tester_key="k", chirp_base_url="https://chirp.clerix.io")
    with pytest.raises(RuntimeError, match="still guesses"):
        create_app(live)
