# Chirp API

A JSON API on top of Chirp. Send text to find ids, then use the ids and filters to search posts.

What we learned about Chirp, and how, is in [docs/research_notes.md](docs/research_notes.md).

## Run it

**Demo, without a key or network** (Python 3.13):

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
```

```bash
.venv/bin/uvicorn tests.demo:create_demo --factory --port 8000
```

**With the real Chirp:** copy `.env.example` to `.env` and fill it in.

| Variable | What it is |
|---|---|
| `TESTER_KEY` | Your Chirp key |
| `PROXIES` | The proxies as `host:port:username:password`, separated by commas |

```bash
.venv/bin/uvicorn app.main:create_app --factory --port 8000
```

Or with Docker, which also reads `.env`:

```bash
docker compose up --build
```

Then open http://localhost:8000/docs to try it in the browser.

Run it as one process. The cache, the sessions and the request limits are in memory, so with
several workers each one would use the full limits.

## Endpoints

| Endpoint | What it does |
|---|---|
| `GET /v1/lookup` | Text in, matching places, hashtags and people out, with ids |
| `GET /v1/search` | Ids and filters in, one page of posts out |
| `GET /v1/filterOptions` | Lists every lookup type and search parameter |
| `GET /health` | Shows whether the key is set, how many proxies there are, and how many are resting after errors |

## Find ids: `/v1/lookup`

```bash
curl "http://localhost:8000/v1/lookup?q=te"
```

| Parameter | Value | What it does |
|---|---|---|
| `q` | 1 to 200 characters, required | Finds names that start with this text. Capitals don't matter |
| `types` | `place`, `hashtag` or `user` | Returns only these types. Repeat it for several: `types=place&types=user` |

- Only the start of the whole name matches: `new york` works, `york` doesn't.
- Chirp returns at most 8 results, and at most 3 people. Type more letters to find the rest.

## Search posts: `/v1/search`

### Filters

These are all the filters we found on Chirp. All of them can be combined, and a post must match every
one.

| Filter | Keeps the posts | Value | Works alone | Example |
|---|---|---|---|---|
| `place_id` | From this place | An id from the lookup | Yes | `place_id=159` |
| `hashtag_id` | With this hashtag | An id from the lookup | Yes | `hashtag_id=60309` |
| `q` | With all these words in the text | 1 to 200 characters | Yes | `q=coffee` |
| `since` | From this moment on, inclusive | A date or a time | No | `since=2025-12-27` |
| `until` | Up to this moment, inclusive | A date or a time | No | `until=2025-12-30` |
| `min_likes` | With at least this many likes | A whole number, 0 or more | No | `min_likes=1000` |

- **Works alone:** a search needs at least one of `place_id`, `hashtag_id` or `q`. Chirp refuses a
  search with only dates or likes.
- **One value each:** `place_id=1&place_id=2` gives a 400, because Chirp has no search by several ids.
- **`q`** matches whole words, in any case and order. It doesn't search hashtags or authors.
- **`since` and `until`** take `2025-12-27` or `2025-12-27T10:00:00Z`. Without a zone the time is UTC.
  `until` with only a date includes that whole day.
- **`min_likes`** uses the real number of likes, but Chirp hides that number in its answers. So the
  `likes` of every post is 0.
- **No filter by person:** the lookup finds people, but we found no way to search their posts.

```bash
curl "http://localhost:8000/v1/search?place_id=159&since=2025-12-27&until=2025-12-30&min_likes=1000"
```

### Paging

A page has up to 20 posts, newest first. For the next page, send only the `next_cursor` you received:

```bash
curl "http://localhost:8000/v1/search?cursor=NEXT_CURSOR"
```

- A cursor stops working when its Chirp session ends, and then you get a 410.
- Chirp stops after 100 posts. To get older ones, search again with `until` set to the time of the
  last post, and skip the posts you already have.

## Responses

Every success has `data`, `page` and `meta`. Only a search fills `page`:

```json
{
  "data": [
    {
      "id": "1024824",
      "text": "Not gonna lie, great finally perfect night pricey opened gem every #tennis #mountain",
      "created_at": "2025-12-31T21:08:10Z",
      "author": {"id": "5192", "name": "great_wildlife192"},
      "place": {"id": "158", "name": "Dubai", "lat": null, "lng": null},
      "hashtags": ["tennis", "mountain"],
      "likes": 0,
      "replies": 0,
      "reposts": 0,
      "impressions": 0
    }
  ],
  "page": {"next_cursor": "eyJ2Ijoy...", "has_more": true, "total": null},
  "meta": {"cached": false}
}
```

Chirp sends 0 for every counter and coordinate. We pass on the counters, and turn the coordinates and
a wrong `total` into `null`.

Every failure has `error`, with a `code`, a `message` and `retryable`:

| Status | `code` | Meaning |
|---|---|---|
| 400 | `invalid_request` | A parameter is wrong, missing or unknown |
| 410 | `cursor_expired` | Start the search again |
| 429 | `too_many_requests` | Chirp's limits are used up. Wait for `Retry-After` seconds |
| 502 | `chirp_error` | Chirp's answer could not be read |
| 503 | `chirp_unavailable` | Chirp gave no usable answer. Wait for `Retry-After` seconds |

## Speed

Measured on the real Chirp for 60 seconds with 10 proxies, every request different:

| | Target | Result |
|---|---|---|
| Lookups | 20 per second | **Reached:** 1200 of 1200 answered |
| Searches | 5 per second | **Reached for about 10 seconds** (the first 48 searches), then about 1.3 per second |

- **Searches:** Chirp allows 10 per minute from one address, and fakes the last two. With 10 proxies
  that is at most 80 per minute. Repeated searches come from our cache for 30 seconds and don't count.
- **Lookups:** Chirp allows 15 per second with 10 proxies. The rest come from answering `ten` from
  a saved `te`. Lookups that share no beginning still stop at 15 per second.

The calculation is in the [research notes](docs/research_notes.md#can-we-reach-the-targets).

## Test it

```bash
.venv/bin/python -m pytest
```

This sends 20 lookups and 5 searches per second, in memory, to a fake Chirp with the real limits. The
searches are expected to fail, for the reason above:

```bash
.venv/bin/python -m scripts.load_test
```

## How it is organised

| Path | What it holds |
|---|---|
| `app/main.py` | The endpoints |
| `app/models.py` | What users send and receive, including the one definition of the filters |
| `app/lookup.py`, `app/search.py` | The two services |
| `app/cache.py`, `app/cursor.py`, `app/errors.py`, `app/config.py` | Support |
| `app/chirp/` | The only part that knows Chirp: requests, retries, limits, sessions, decoding, parsing |
| `app/chirp/botcheck.py` | Passes the bot check, by running Chirp's own script in a JavaScript engine |
| `app/chirp/browser.py` | Connects the way Chrome does |
| `scripts/explore.py` | Sends one request to the real Chirp and saves the response |
| `scripts/load_test.py` | The load test |
| `tests/fixtures/` | Real answers from Chirp, as JSON. The tests need them ([list](docs/research_notes.md#recorded-files)) |
| `docs/research_notes.md` | What we found, the dead ends, and what is still open |
| `docs/optional_ideas.md` | An idea we did not build |
| `docs/review_checklist.md` | Our own progress in reviewing the code |
