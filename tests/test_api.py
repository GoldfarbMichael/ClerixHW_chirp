import asyncio

import pytest

from app import cursor
from tests.conftest import KEY

pytestmark = pytest.mark.asyncio


async def test_lookup_returns_every_type_with_ids(start):
    api, _ = start()
    body = (await api.get("/v1/lookup", params={"q": "paris"})).json()
    assert body["data"][0] == {"type": "place", "id": "42", "name": "Paris"}
    assert {i["type"] for i in body["data"]} == {"place", "hashtag", "person"}
    assert body["page"] is None and body["meta"] == {"cached": False}


async def test_lookup_types_is_a_list(start):
    api, _ = start()
    params = {"q": "paris", "types": ["hashtag", "person"]}
    data = (await api.get("/v1/lookup", params=params)).json()["data"]
    assert [i["type"] for i in data] == ["hashtag", "person"]


async def test_search_by_several_ids_and_a_filter(start):
    api, _ = start()
    params = {"place_id": ["42", "77"], "media": "photo"}
    posts = (await api.get("/v1/search", params=params)).json()["data"]
    assert {p["place"]["id"] for p in posts} == {"42", "77"}
    assert {p["media"] for p in posts} == {"photo"}
    assert posts[0]["created_at"] == "2026-12-27T10:00:00Z"
    assert set(posts[0]) == {"id", "text", "created_at", "author", "place", "hashtags", "media"}


async def test_paging_reaches_every_post_once(start):
    api, _ = start()
    ids, params = [], {"place_id": "42", "limit": 25}
    while params:
        body = (await api.get("/v1/search", params=params)).json()
        ids += [p["id"] for p in body["data"]]
        following = body["page"]["next_cursor"]
        assert body["page"]["has_more"] == (following is not None)
        params = {"cursor": following} if following else None
    assert len(ids) == len(set(ids)) == 60


@pytest.mark.parametrize(
    "path",
    [
        "/v1/lookup",
        "/v1/lookup?q=%20",
        "/v1/lookup?q=a&types=planet",
        "/v1/lookup?q=a&q=b",
        "/v1/lookup?q=a&limit=5",
        "/v1/search",
        "/v1/search?limit=5",
        "/v1/search?colour=red",
        "/v1/search?place_id=",
        "/v1/search?media=photo&media=video",
        "/v1/search?cursor=nonsense",
        "/v1/search?cursor=eyJ2Ijox",
        f"/v1/search?place_id=42&cursor={cursor.pack({'place_id': ['42']}, '20')}",
        f"/v1/search?cursor={cursor.pack({'colour': 'red'}, '20')}",
        f"/v1/search?cursor={cursor.pack({}, '20')}",
    ],
)
async def test_bad_requests_get_a_clear_400(start, path):
    api, fake = start()
    response = await api.get(path)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_request"
    assert response.json()["error"]["message"]
    assert not fake.state.calls  # Chirp was never asked


async def test_expired_cursor(start):
    api, _ = start()
    old = cursor.pack({"place_id": ["42"]}, "expired")
    response = await api.get("/v1/search", params={"cursor": old})
    assert response.status_code == 410
    assert response.json()["error"]["code"] == "cursor_expired"


async def test_unknown_page_uses_the_same_error_format(start):
    api, _ = start()
    response = await api.get("/nope")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def test_filter_options_match_the_search(start):
    api, _ = start()
    data = (await api.get("/v1/filterOptions")).json()["data"]
    assert data["lookup_types"] == ["place", "hashtag", "person"]
    by_name = {p["name"]: p for p in data["search_parameters"]}
    assert set(by_name) == {"place_id", "hashtag_id", "person_id", "media"}
    assert (by_name["place_id"]["type"], by_name["place_id"]["multiple"]) == ("id", True)
    assert (by_name["media"]["type"], by_name["media"]["multiple"]) == ("choice", False)
    assert by_name["media"]["values"] == ["photo", "video"]


async def test_a_repeated_lookup_comes_from_the_cache(start):
    api, fake = start()
    first = (await api.get("/v1/lookup?q=new york")).json()
    second = (await api.get("/v1/lookup?q=new   york")).json()
    assert (first["meta"]["cached"], second["meta"]["cached"]) == (False, True)
    assert first["data"] == second["data"]
    assert fake.state.calls["/api/suggest"] == 1


async def test_failures_and_old_answers_are_not_reused(start):
    api, fake = start(lookup_cache_seconds=0.05)
    fake.state.down = {f"fake-{n}" for n in range(1, 11)}
    assert (await api.get("/v1/lookup?q=paris")).status_code == 503
    fake.state.down = set()
    assert (await api.get("/v1/lookup?q=paris")).status_code == 200
    await asyncio.sleep(0.06)
    assert (await api.get("/v1/lookup?q=paris")).json()["meta"]["cached"] is False


async def test_the_key_never_reaches_the_user(start):
    api, _ = start()
    for path in ["/v1/lookup?q=paris", "/v1/search?place_id=42", "/health", "/openapi.json"]:
        response = await api.get(path)
        assert KEY not in response.text + str(response.headers)
