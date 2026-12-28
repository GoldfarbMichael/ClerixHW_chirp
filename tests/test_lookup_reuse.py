"""Answering a longer lookup from a shorter one, checked on real answers from Chirp.

fixtures/lookups.json holds 1- to 3-letter lookups (and a few longer) from 2026-12-27.
"""

import json
from pathlib import Path

from app.config import Settings
from app.lookup import LookupService
from app.models import LookupQuery

REAL = json.loads(Path("tests/fixtures/lookups.json").read_text())


class Recorded:
    """Chirp, answering from the recording."""

    def __init__(self):
        self.calls = []

    async def lookup(self, text):
        self.calls.append(text)
        return {"items": [dict(zip(("type", "id", "label"), i)) for i in REAL[text]]}


def service(**settings):
    chirp = Recorded()
    return LookupService(chirp, Settings(_env_file=None, **settings)), chirp


async def ask(lookups, text):
    items, cached = await lookups.run(LookupQuery(q=text))
    return [[i.type, i.id, i.name] for i in items], cached


async def test_reused_answers_equal_the_real_ones():
    lookups, chirp = service()
    for text in sorted(REAL, key=len):
        expected = [[t, str(i), label.lstrip("#@")] for t, i, label in REAL[text]]
        assert (await ask(lookups, text))[0] == expected, text
    reused = len(REAL) - len(chirp.calls)
    assert reused > 300


async def test_a_complete_answer_is_reused():
    lookups, chirp = service()
    await ask(lookups, "te")
    assert await ask(lookups, "TEN") == ([["hashtag", "60309", "tennis"]], True)
    assert await ask(lookups, "tel  aviv") == ([["place", "159", "Tel Aviv"]], True)
    assert chirp.calls == ["te"]


async def test_a_cut_answer_is_not_reused():
    lookups, chirp = service()
    await ask(lookups, "t")  # 8 results: the maximum
    await ask(lookups, "ti")  # 3 people: their maximum
    await ask(lookups, "tin")
    assert chirp.calls == ["t", "ti", "tin"]


async def test_an_old_answer_is_not_reused():
    lookups, chirp = service(lookup_cache_seconds=0)
    await ask(lookups, "te")
    await ask(lookups, "ten")
    assert chirp.calls == ["te", "ten"]
