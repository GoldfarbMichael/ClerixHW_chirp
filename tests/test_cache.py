from app.cache import Cache


async def test_a_full_cache_drops_the_oldest_answer():
    cache = Cache(seconds=60, max_items=2)

    async def load():
        return "answer"

    for key in ["a", "b", "c"]:
        await cache.get(key, load)
    assert await cache.get("c", load) == ("answer", True)
    assert await cache.get("b", load) == ("answer", True)
    assert await cache.get("a", load) == ("answer", False)
