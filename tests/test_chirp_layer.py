import asyncio

import pytest

from app.chirp import botcheck, proxies
from app.chirp.proxies import Budget, Proxy, ProxyPool
from app.chirp.wire import Schema
from app.config import Settings, parse_proxy
from app.errors import TooManyRequests
from app.main import create_app
from tests.fake_chirp import Numbering


def proxy(name: str = "a", limit: int = 5) -> Proxy:
    return Proxy(name, None, Budget(limit), Budget(limit))


async def test_a_broken_proxy_costs_a_retry_not_a_failure(start):
    api, fake = start()
    fake.state.down = {"p1", "p2"}
    for n in range(20):
        assert (await api.get(f"/v1/lookup?q={n:02} te")).status_code == 200


async def test_requests_do_not_wait_for_a_hanging_proxy(start):
    api, _ = start(hanging="p1")
    async with asyncio.timeout(2):  # its rest alone takes 5 seconds
        replies = await asyncio.gather(*[api.get(f"/v1/lookup?q={n:02} te") for n in range(40)])
    assert {r.status_code for r in replies} == {200}


async def test_a_limited_proxy_rests(start):
    api, fake = start()
    fake.state.limits = {"p1": 1}  # opening a session already uses this one up
    replies = await asyncio.gather(*[api.get(f"/v1/lookup?q={n:02} te") for n in range(15)])
    assert [r.status_code for r in replies] == [200] * 15
    assert (await api.get("/health")).json()["data"]["proxies_resting"] == 1


async def test_a_rejected_session_is_replaced(start):
    api, fake = start()
    await asyncio.gather(*[api.get(f"/v1/lookup?q={n:02} te") for n in range(2)])
    fake.state.sessions.clear()
    assert (await api.get("/v1/lookup?q=again")).status_code == 200


async def test_a_cursor_dies_with_its_session(start):
    api, fake = start()
    following = (await api.get("/v1/search?place_id=159")).json()["page"]["next_cursor"]
    fake.state.sessions.clear()
    for _ in range(2):  # rejected by Chirp the first time, known to be dead the second time
        response = await api.get("/v1/search", params={"cursor": following})
        assert response.status_code == 410
        assert response.json()["error"]["code"] == "cursor_expired"


async def test_a_renewed_session_keeps_its_cursors(start, monkeypatch):
    monkeypatch.setattr("app.chirp.session.RENEW_EARLY_SECONDS", 150)  # renew every time
    api, fake = start()
    following = (await api.get("/v1/search?place_id=159")).json()["page"]["next_cursor"]
    assert (await api.get("/v1/search", params={"cursor": following})).status_code == 200
    assert fake.state.calls["/api/v1/validate"] == 2 and len(fake.state.sessions) == 1


@pytest.mark.parametrize("kind", ["zeros", "empty", "no score"])
@pytest.mark.parametrize("path", ["/v1/search?place_id=159", "/v1/lookup?q=te"])
async def test_a_fake_answer_is_retried_on_another_proxy(start, kind, path):
    api, fake = start()
    fake.state.fakes = [kind]
    data = (await api.get(path)).json()["data"]
    assert data and all(item["id"] != "0" for item in data)
    assert len(fake.state.sessions) == 2


async def test_a_fake_page_does_not_end_the_paging(start):
    """A cursor can't move to another proxy, so the user is told to repeat it later."""
    api, fake = start()
    following = (await api.get("/v1/search?place_id=159")).json()["page"]["next_cursor"]
    fake.state.fakes = ["empty"]
    response = await api.get("/v1/search", params={"cursor": following})
    assert response.status_code == 503 and response.json()["error"]["retryable"] is True
    assert response.headers["Retry-After"] == "60"
    assert len(fake.state.bodies) == 2  # repeating it at once would only use up the limit
    body = (await api.get("/v1/search", params={"cursor": following})).json()
    assert len(body["data"]) == 20 and body["page"]["has_more"]


async def test_searches_on_one_proxy_are_spaced():
    budget = Budget(limit=8, gap=0.5)
    waits = [budget.book(), budget.book(), budget.book()]
    assert waits == pytest.approx([0, 0.5, 1], abs=0.05)
    assert budget.book(spaced=False) == pytest.approx(1, abs=0.05)  # a bot check adds no gap


async def test_only_fake_answers_give_503_and_are_not_cached(start):
    api, fake = start()
    fake.state.fakes = ["zeros", "empty", "zeros"]
    response = await api.get("/v1/search?place_id=159")
    assert response.status_code == 503 and response.json()["error"]["retryable"] is True
    body = (await api.get("/v1/search?place_id=159")).json()
    assert len(body["data"]) == 20 and body["meta"]["cached"] is False


async def test_a_real_empty_answer_is_not_a_fake(start):
    api, fake = start()
    body = (await api.get("/v1/search?q=nothing")).json()
    assert body["data"] == [] and fake.state.calls["/api/v1/search/posts"] == 1


async def test_chirp_down_gives_503(start):
    api, fake = start()
    fake.state.down = {f"p{n}" for n in range(1, 11)}
    response = await api.get("/v1/search?place_id=42")
    assert response.status_code == 503
    assert response.json()["error"]["retryable"] is True
    assert int(response.headers["Retry-After"]) > 0


async def test_used_up_limits_give_429_before_chirp_does(start):
    api, _ = start()
    # Each of the ten sessions can do 5 searches, after the 3 calls of its bot check.
    replies = [await api.get(f"/v1/search?q=te {n}") for n in range(55)]
    assert [r.status_code for r in replies] == [200] * 50 + [429] * 5
    assert int(replies[-1].headers["Retry-After"]) > 50


async def test_lookups_and_searches_have_separate_limits(start):
    api, _ = start(proxies="10.0.0.1:80:u:p")
    searches = [(await api.get(f"/v1/search?q=te {n}")).status_code for n in range(6)]
    lookups = [(await api.get(f"/v1/lookup?q={n:02} te")).status_code for n in range(90)]
    assert searches == [200] * 5 + [429]
    assert lookups == [200] * 89 + [429]  # opening the session used one


async def test_a_budget_waits_for_the_window(monkeypatch):
    monkeypatch.setattr(proxies, "WINDOW_SECONDS", 0.2)
    pool = ProxyPool([proxy("a", 2), proxy("b", 2)], rest_seconds=1)
    began = asyncio.get_running_loop().time()
    used = [p.name for p in await asyncio.gather(*[pool.acquire("ip") for _ in range(8)])]
    assert used.count("a") == used.count("b") == 4
    assert asyncio.get_running_loop().time() - began == pytest.approx(0.2, abs=0.08)


async def test_too_long_a_wait_gives_429():
    pool = ProxyPool([proxy(limit=1)], rest_seconds=1)
    await pool.acquire("ip")
    with pytest.raises(TooManyRequests) as e:
        await pool.acquire("ip")
    assert e.value.retry_after == pytest.approx(61, abs=0.5)


def test_repeated_failures_rest_longer():
    p = proxy()
    pool = ProxyPool([p], rest_seconds=5)
    pool.rest(p)
    assert p.wait_seconds("ip") == pytest.approx(5, abs=0.1)
    p.resting_until = 0
    pool.rest(p)
    assert p.wait_seconds("ip") == pytest.approx(10, abs=0.1)


def test_answers_are_decoded_with_the_numbers_of_their_session():
    post = {"id": 7, "text": "שלום", "created_at": 1_300_000_000, "hashtags": ["a", "b"]}
    for seed in range(5):
        numbering = Numbering(seed)
        schema = Schema.from_script(numbering.script())
        data = numbering.encode("Resp", {"items": [post], "next_cursor": ""})
        decoded = schema.decode(data, "Resp")
        assert decoded["next_cursor"] == "" and decoded["total"] is None
        assert {k: decoded["items"][0][k] for k in post} == post


def test_a_cut_off_answer_never_crashes():
    numbering = Numbering(1)
    schema = Schema.from_script(numbering.script())
    place = {"id": 1, "name": "Tel Aviv", "lat": 32.1, "lng": 34.8}
    data = numbering.encode("Resp", {"items": [{"id": 7, "text": "hi", "place": place}]})
    for length in range(1, len(data)):
        with pytest.raises(ValueError):
            schema.decode(data[:length], "Resp")
    with pytest.raises(ValueError):
        Schema(schema.messages, 0).decode(numbering.encode("Place", place)[:-1], "Place")


def test_proxy_format():
    assert parse_proxy("1.2.3.4:80:user:p@ss:word") == "http://user:p%40ss%3Aword@1.2.3.4:80"
    with pytest.raises(ValueError) as e:
        parse_proxy("1.2.3.4:80:hunter2")
    assert "hunter2" not in str(e.value)


def test_the_app_says_when_the_bot_check_is_missing(monkeypatch):
    monkeypatch.setattr(botcheck, "READY", False)
    with pytest.raises(RuntimeError, match="botcheck.py"):
        create_app(Settings(_env_file=None, tester_key="k"))
