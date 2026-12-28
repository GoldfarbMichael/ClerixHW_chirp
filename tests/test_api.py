import asyncio

import pytest

from app import cursor
from app.chirp.client import Position
from tests.conftest import KEY
from tests.demo import TEN_PROXIES

AT = Position("p1", "session", "chirp-cursor")


async def test_lookup_returns_every_type_with_ids(start):
    api, _ = start()
    body = (await api.get("/v1/lookup", params={"q": "te"})).json()
    assert body["data"] == [
        {"type": "place", "id": "159", "name": "Tel Aviv", "count": 3},
        {"type": "hashtag", "id": "60309", "name": "tennis", "count": 3},
        {"type": "hashtag", "id": "34717", "name": "tea", "count": 3},
    ]
    assert body["page"] is None and body["meta"] == {"cached": False}


async def test_lookup_types_is_a_list(start):
    api, _ = start()
    for types, names in [(["place"], 1), (["place", "hashtag"], 3), (["user"], 0)]:
        data = (await api.get("/v1/lookup", params={"q": "te", "types": types})).json()["data"]
        assert len(data) == names


async def test_lookup_finds_people(start):
    api, _ = start()
    data = (await api.get("/v1/lookup?q=tin&types=user")).json()["data"]
    assert data[0] == {"type": "user", "id": "31", "name": "tiny_recycling42", "count": 3}


async def test_lookup_sends_special_characters_safely(start):
    api, fake = start()
    response = await api.get("/v1/lookup", params={"q": "te &x=1/תל#?"})
    assert response.status_code == 200
    assert fake.state.texts == ["te &x=1/תל#?"]


async def test_a_post_is_clean(start):
    api, fake = start()
    post = (await api.get("/v1/search?hashtag_id=60309")).json()["data"][0]
    assert post == {
        "id": "1000000",
        "text": "Café number 0 #tennis",
        "created_at": "2025-12-31T21:08:10Z",
        "author": {"id": "0", "name": "user_0"},
        "place": {"id": "159", "name": "Tel Aviv", "lat": None, "lng": None},
        "hashtags": ["tennis"],
        "likes": 0,
        "replies": 0,
        "reposts": 1,
        "impressions": 9,
    }
    assert fake.state.bodies == [{"hashtag_id": 60309}]


async def test_search_by_text(start):
    api, _ = start()
    posts = (await api.get("/v1/search?q=coffee")).json()["data"]
    assert posts and all("coffee" in p["text"] for p in posts)


# The newest fake post is from 2025-12-31T21:08:10Z, and each next one is a minute older.
@pytest.mark.parametrize(
    ("dates", "sent", "first", "last"),
    [
        ({"since": "2025-12-31T21:06:10Z"}, {"since": 1767215170}, "21:08:10", "21:06:10"),
        ({"since": "2025-12-31T23:06:10+02:00"}, {"since": 1767215170}, "21:08:10", "21:06:10"),
        ({"since": "1767215170"}, {"since": 1767215170}, "21:08:10", "21:06:10"),
        ({"until": "2025-12-31"}, {"until": 1767225599}, "21:08:10", "20:49:10"),
        (
            {"since": "2025-12-31T21:00:00", "until": "2025-12-31T21:05:10"},
            {"since": 1767214800, "until": 1767215110},
            "21:05:10",
            "21:00:10",
        ),
    ],
)
async def test_since_and_until(start, dates, sent, first, last):
    api, fake = start()
    reply = await api.get("/v1/search", params={"q": "number"} | dates)
    times = [p["created_at"][11:19] for p in reply.json()["data"]]
    assert (times[0], times[-1]) == (first, last)
    assert fake.state.bodies == [{"q": "number"} | sent]


async def test_min_likes(start):
    api, fake = start()
    posts = (await api.get("/v1/search?q=number&min_likes=30")).json()["data"]
    assert posts[0]["id"] == "1000030"  # each fake post has one like more than the one before
    assert fake.state.bodies == [{"q": "number", "min_likes": 30}]


async def test_paging_keeps_the_filters(start):
    api, fake = start()
    filters = {"since": "2025-12-31T20:00:00Z", "until": "2025-12-31", "min_likes": 5}
    page = (await api.get("/v1/search", params={"q": "number"} | filters)).json()["page"]
    assert (await api.get("/v1/search", params={"cursor": page["next_cursor"]})).status_code == 200
    first, second = fake.state.bodies
    assert second == first | {"cursor": second["cursor"]}


async def test_paging_reaches_the_last_page_on_one_session(start):
    api, fake = start()
    ids, params = [], {"place_id": "159"}
    while params:
        body = (await api.get("/v1/search", params=params)).json()
        ids += [p["id"] for p in body["data"]]
        following = body["page"]["next_cursor"]
        assert body["page"]["has_more"] == (following is not None)
        assert body["page"]["total"] is None  # Chirp said 0, which can't be true
        params = {"cursor": following} if following else None
    assert len(ids) == len(set(ids)) == 100
    assert len(fake.state.sessions) == 1


@pytest.mark.parametrize(
    "path",
    [
        "/v1/lookup",
        "/v1/lookup?q=%20",
        "/v1/lookup?q=a&types=planet",
        "/v1/lookup?q=a&q=b",
        "/v1/lookup?q=a&limit=5",
        "/v1/search",
        "/v1/search?colour=red",
        "/v1/search?since=2025-12-31",  # Chirp needs an id or text too
        "/v1/search?min_likes=5",
        "/v1/search?q=a&min_likes=-1",
        "/v1/search?q=a&min_likes=many",
        "/v1/search?q=a&since=yesterday",
        "/v1/search?q=a&until=9999-12-31",
        "/v1/search?q=a&since=2025-12-31&until=2025-12-30",
        "/v1/search?place_id=paris",
        "/v1/search?place_id=1&place_id=2",
        "/v1/search?cursor=nonsense",
        "/v1/search?cursor=eyJ2Ijox",
        f"/v1/search?place_id=42&cursor={cursor.pack({'place_id': '42'}, AT)}",
        f"/v1/search?cursor={cursor.pack({'colour': 'red'}, AT)}",
        f"/v1/search?cursor={cursor.pack({}, AT)}",
    ],
)
async def test_bad_requests_get_a_clear_400(start, path):
    api, fake = start()
    response = await api.get(path)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_request"
    assert response.json()["error"]["message"]
    assert not fake.state.calls  # Chirp was never asked


async def test_the_longest_search_still_fits_in_a_cursor():
    assert len(cursor.pack({"q": "ת" * 200, "place_id": "9" * 18}, AT._replace(cursor="x" * 500))) < 4000


async def test_unknown_page_uses_the_same_error_format(start):
    api, _ = start()
    response = await api.get("/nope")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def test_filter_options_match_the_search(start):
    api, _ = start()
    data = (await api.get("/v1/filterOptions")).json()["data"]
    assert data["lookup_types"] == ["place", "hashtag", "user"]
    kinds = {p["name"]: p["type"] for p in data["search_parameters"]}
    assert kinds == {"place_id": "id", "hashtag_id": "id", "q": "text", "since": "date", "until": "date", "min_likes": "number"}


async def test_a_repeated_lookup_comes_from_the_cache(start):
    api, fake = start()
    first = (await api.get("/v1/lookup?q=tel aviv")).json()
    second = (await api.get("/v1/lookup?q=tel   aviv")).json()
    assert (first["meta"]["cached"], second["meta"]["cached"]) == (False, True)
    assert first["data"] == second["data"]
    assert fake.state.calls["/api/v1/typeahead"] == 1


async def test_failures_and_old_answers_are_not_reused(start):
    api, fake = start(lookup_cache_seconds=0.05, proxy_rest_seconds=0.01)
    fake.state.down = {f"p{n}" for n in range(1, 11)}
    assert (await api.get("/v1/lookup?q=te")).status_code == 503
    fake.state.down = set()
    assert (await api.get("/v1/lookup?q=te")).status_code == 200
    await asyncio.sleep(0.06)
    assert (await api.get("/v1/lookup?q=te")).json()["meta"]["cached"] is False


async def test_secrets_never_reach_the_user(start):
    api, fake = start()
    search = await api.get("/v1/search?place_id=159")
    others = [await api.get(p) for p in ["/v1/lookup?q=te", "/health", "/openapi.json"]]
    unpacked = str(cursor.unpack(search.json()["page"]["next_cursor"]))
    seen = unpacked + "".join(r.text + str(r.headers) for r in [search, *others])
    assert KEY not in seen
    assert not any(token in seen for token in fake.state.sessions)
    assert not any(p.split(":")[0] in seen for p in TEN_PROXIES.split(","))
