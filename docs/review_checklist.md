# Code review checklist

We follow one request through the code. A file is ticked once it has been explained and is clear.

**1. The public side**
- [x] `app/models.py`
- [x] `app/main.py`

**2. A lookup**
- [x] `app/lookup.py`
- [x] `app/cache.py`

**3. Calling Chirp**
- [ ] `app/chirp/client.py`
- [x] `app/chirp/proxies.py`
- [x] `app/chirp/session.py`

**4. The cleanup**
- [ ] `app/chirp/parse.py`

**5. A search**
- [ ] `app/search.py`
- [ ] `app/cursor.py`

**6. Support**
- [ ] `app/config.py`
- [ ] `app/errors.py`

**7. Proof**
- [ ] `tests/fake_chirp.py`
- [ ] `tests/conftest.py`, `tests/test_api.py`, `tests/test_chirp_layer.py`
- [ ] `scripts/load_test.py`

**8. Exploring**
- [ ] `scripts/explore.py`

## Changes to make

Anything we decide to change during the review goes here.

- [x] Remove `limit` from the lookup. It saved Chirp no work and could hide matches from the user.
- [ ] After exploring: keep `limit` in the search only if Chirp lets us choose the page size.
- [ ] After exploring: limit the number of ids per search, so that `next_cursor` always fits in its
  4,000 characters. Today a search with very many ids gets a cursor that our own API rejects.
  Check how many ids Chirp accepts, how long they are, and how long its own cursor is. Add a test.
- [ ] After the implementation: look at how `choice` and the other kinds in `SearchParameter.type`
  are really used in `/v1/filterOptions`. Remove the kinds that no filter uses (`text` and `number`
  have none today), and add `date` if Chirp has date filters.
- [x] Remove `gate.py` (the waiting queues). The proxy pool already returns a 429 when the wait is
  over 10 seconds. The cost: a flood of lookups can now slow down searches.
- [x] Simplify `cache.py`: identical requests at the same moment no longer share one Chirp call.
- [x] Keep at most 500 searches in the cache instead of 5,000, to save memory.
- [x] Fix the dead-proxy wait in `client.py`: requests queued behind a hanging proxy now move to
  another one at once, instead of waiting out its rest.
