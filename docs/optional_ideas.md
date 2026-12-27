# Optional ideas

Ideas to build only if there is time left after the core requirements work.

## `pages=all` on search

**Status:** optional, not started.

**What:** by default, `/search` returns one page plus a `next_cursor`. With `pages=all` (or `pages=max`), the backend fetches all the pages itself and returns one combined list without duplicates.

```
GET /search?place_id=42&pages=all
```

**How it could work**

1. If Chirp returns a total, work out the number of pages first. If it does not, fetch until there are no more pages.
2. If the number of pages is above a threshold, tell the user that the search can take longer.
3. Allow more time for these searches than for normal ones.

**Things to solve**

- **Page count:** Chirp may not return a total, so the number of pages may only be known at the end.
- **Warning the user:** a normal HTTP request gets one response, so a warning cannot arrive before the results.
- **Wait limit:** the user's client has its own timeout, which the server cannot extend.
- **Load:** one search can become many Chirp calls. These searches need their own concurrency limit, so that normal searches still reach 5 per second.

**Ways to handle long searches**

| Option | How it works | Downside |
|---|---|---|
| Time budget (suggested) | Fetch for up to about 20 seconds, then return what we have plus a `next_cursor` | Large results need more than one request |
| Streaming | Send each page as it arrives | Harder for the client to read |
| Background job | Return a job id, and the user checks progress | The most code to build |

Example response with a time budget:

```json
{
  "results": [],
  "pages_fetched": 35,
  "total_pages": 50,
  "complete": false,
  "next_cursor": "abc123",
  "message": "More results available. Continue with next_cursor."
}
```

`total_pages` is `null` if Chirp does not return a total.

**Check while exploring Chirp**

- Does the search response include a total?
- Is there a cap on the number of pages? If it is only a few pages, `pages=all` is cheap and could become the default.
- Do cursors expire, and how quickly?
