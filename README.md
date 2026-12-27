# Chirp API

A JSON API on top of Chirp. Send text to find ids, then use the ids and filters to search posts.

> **Status: skeleton.** It runs against a fake Chirp in `tests/fake_chirp.py`. The Chirp paths,
> field names and filters are guesses until the real site has been explored.

## Run it

Copy `.env.example` to `.env` and fill it in:

| Variable | What it is |
|---|---|
| `TESTER_KEY` | Your Chirp key. Not needed with the fake Chirp. |
| `PROXIES` | The proxies as `host:port:username:password`, separated by commas |
| `CHIRP_BASE_URL` | Which Chirp to call. The default is the fake one. |

**With Docker:**

```bash
docker compose up --build
```

**With Python 3.13:**

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
```

Start the fake Chirp in one terminal:

```bash
.venv/bin/uvicorn tests.fake_chirp:create_fake_chirp --factory --port 9000
```

Start the API in another:

```bash
.venv/bin/uvicorn app.main:create_app --factory --port 8000
```

Then open http://localhost:8000/docs to try it in the browser.

Run it as one process. The cache and the proxy limits are in memory, so with several workers
each one would use the full limits.

## Use it

| Endpoint | What it does |
|---|---|
| `GET /v1/lookup` | Text in, matching places, hashtags and people out, with ids |
| `GET /v1/search` | Ids and filters in, one page of posts out |
| `GET /v1/filterOptions` | Lists every lookup type and search parameter |
| `GET /health` | Shows whether the key is set and how many proxies are usable |

```bash
curl "http://localhost:8000/v1/lookup?q=paris"
```

```bash
curl "http://localhost:8000/v1/search?place_id=42&place_id=77&media=photo"
```

For the next page, send only the `next_cursor` you received:

```bash
curl "http://localhost:8000/v1/search?cursor=NEXT_CURSOR"
```

Every success has `data`, `page` and `meta`. Every failure has `error` with a `code`, a `message`
and `retryable`.

## Test it

```bash
.venv/bin/python -m pytest
```

This checks 20 lookups and 5 searches per second in memory, against the fake Chirp:

```bash
.venv/bin/python -m scripts.load_test
```

## How it is organised

- `app/main.py`: the endpoints
- `app/models.py`: what users send and receive, including the one definition of the filters
- `app/lookup.py`, `app/search.py`: the two services
- `app/cache.py`, `app/cursor.py`, `app/errors.py`, `app/config.py`: support
- `app/chirp/`: the only part that knows Chirp (requests, retries, proxies, sessions, parsing)
- `scripts/explore.py`: sends one request to the real Chirp and saves the response
- `docs/`: research notes and optional ideas
