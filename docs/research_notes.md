# Research notes

What we learn about Chirp, including dead ends. Never write the key or proxy passwords here.

**So far no request has been sent to Chirp.** Everything below the first section is still open.

## Known from the guide

- The key goes in the `x-tester` header on every request. The site link also carries it as `?t=`.
- The key works for 3 hours from its first request, then the platform stops responding to it.
- There is no API documentation.
- Targets for our API: 20 lookups and 5 searches per second.

## Questions to answer

| Question | Answer | Where it goes |
|---|---|---|
| Does Chirp need a token or cookie besides the key? | | `app/chirp/session.py` |
| Is the limit per IP, per key or per session, and how high is it? | | `RATE_PER_PROXY` in `app/config.py` |
| Does one lookup call return all types? | | `app/lookup.py` |
| Which types and filters exist? | | `app/models.py`, `app/chirp/parse.py` |
| Can one search take several ids of the same type? Does it mean any or all? | | `app/models.py` |
| Can we choose the page size? If not, remove `limit` from the search. | | `app/models.py` |
| How does paging work, and where does it stop? Do cursors expire, or depend on the IP? | | `app/search.py`, `app/cursor.py` |

## Guesses in the code to replace

Search the code for `GUESS`. They match the fake Chirp, not the real one.

- Paths and token handling: `app/chirp/client.py`, `app/chirp/session.py`
- Raw field names: `app/chirp/parse.py`
- The `media` filter: `app/models.py`
- One call returning every type: `app/lookup.py`

When they are replaced, set `ENDPOINTS_CONFIRMED = True` in `app/chirp/client.py`. Until then the
API refuses to start against the real Chirp.

## Notes from building offline

- Our pace per proxy must stay below Chirp's real limit. In a test where every proxy was over its
  limit at once, some requests still failed after 2 retries, because the other proxies were full too.

## Exploration log

Save each response with `python -m scripts.explore PATH --name NAME --live`. The first one starts
the 3-hour window.

| Time | What we tried | What happened | What it means |
|---|---|---|---|

## Dead ends

## Fields we dropped, and why
