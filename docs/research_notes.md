# Research notes

What we learned about Chirp, including dead ends. Never write the key or proxy passwords here.

All tests ran on 2026-12-27, inside the 3-hour key window (19:53 to about 22:53). Times are Israel
time, unless marked UTC.

**Contents**

1. [Summary](#summary)
2. [How the flow works](#how-the-flow-works)
3. [Bot check](#bot-check)
4. [Lookup](#lookup)
5. [Search and filters](#search-and-filters)
6. [Paging and cursors](#paging-and-cursors)
7. [Limits](#limits)
8. [Fake answers](#fake-answers)
9. [Can we reach the targets?](#can-we-reach-the-targets)
10. [Fields we dropped, and why](#fields-we-dropped-and-why)
11. [Dead ends and mistakes](#dead-ends-and-mistakes)
12. [Still open](#still-open)
13. [Recorded files](#recorded-files)
14. [Timeline](#timeline)

## Summary

- Chirp has two useful calls: a lookup by text, and a search by `place_id`, `hashtag_id` or `q`.
- The search has three more filters that its page never uses: `since`, `until` and `min_likes`.
- Before either call, a client must pass a bot check, and then sign every request.
- Chirp sends **fake answers with status 200** to clients it does not trust. The `x-edge-score` header
  gives them away.
- Limits are counted per address, not per key or session. With 10 proxies we reach 20 lookups per
  second, but not 5 different searches per second.

## How the flow works

Read from the page and `/static/app.js`, then confirmed with a browser recording and our own requests.

| Step | Request | What it gives |
|---|---|---|
| 1 | `POST /api/v1/session` | A session token |
| 2 | `GET /api/v1/boot` | A script, different for each session |
| 3 | `GET /api/v1/challenge` | A `nonce` and a difficulty (`bits`) |
| 4 | `POST /api/v1/validate` | Approval for 150 seconds, in return for the proof of work and a description of the device |
| 5 | `GET /api/v1/typeahead?q=` | **Lookup:** `items`, each with a type, a numeric id, a label and a count |
| 5 | `POST /api/v1/search/posts` | **Search:** `items`, `next_cursor` and `total`, for a JSON body with the filters |

- The key goes in the `x-tester` header of every request.
- Steps 4 and 5 are signed: `x-session`, `x-ts`, `x-seq`, `x-sig` and `x-edge-key`.
- To renew an approval, repeat steps 2 to 4 with the same token.
- 401 means the session is gone, 429 means too many requests.

**How answers are decoded:** answers are JSON or protobuf. The script of each session contains a table
with the field numbers, their names and a date offset, so `app/chirp/wire.py` reads the table from the
script. Dates are zigzag numbers plus the offset. This gives 2025-12-31 for the newest #tennis post.

**Two probable traps, which we did not open:**
- `/api/v1/users/all`: an invisible link on the home page.
- `/api/v1/export`: mentioned in every search answer.

## Bot check

**The boot script** has the functions `pow`, `proof` and `sign`, and a value `edge`. We run it in a
JavaScript engine (`mini-racer`). Offline, it gave the same proof and all 9 signatures as the browser
recording. The signature covers the path with its `?query`.

**The connection must look like Chrome too.** Chirp refuses Python's own `User-Agent` on `/session`
with a 403. With a better one, it answers 200 but with ids of 0 and empty names. This goes with a low
`x-edge-score`:

| What we sent | Score | Names |
|---|---|---|
| Python connection, with only a browser `User-Agent` or with all browser headers | 8 to 21 | None |
| Chrome connection (`curl_cffi`), without all the browser headers | 11 to 20 | None |
| Chrome connection and all browser headers | 46 to 62 | All |

**Two problems with `mini-racer`:**
- An open engine stops Python from exiting, so we close it with its session.
- Several engines starting at the same moment crash the whole process (12 of 12 tries with 10
  engines). With a lock around the start, 0 of 12 crashed.

## Lookup

Tested with about 1150 lookups, saved in `tests/fixtures/lookups.json`.

- **One call returns all types:** `place`, `hashtag` and `user`. A user's label starts with `@`, a
  hashtag's with `#`.
- **Only the start of the whole name matches.** `new york` finds New York, `york` finds nothing.
- **Capitals don't matter. Extra spaces, `#` and `@` do:** with them it finds nothing.
- **An answer is cut at 8 results, and at 3 people,** without saying so. For example, `tin` gives three
  `@tiny_...` people, but not `@tiny_desert290`, who wrote a post we saw. A longer text finds the rest.
- **So a complete answer for `te` also answers `ten`.** We compared this with Chirp's own answer in 410
  cases, and all were equal, order included. We use it to call Chirp less often.

## Search and filters

A search needs `place_id`, `hashtag_id` or `q`. The others alone give a 400. All six can be combined,
and a post must match all of them.

| Filter | Value Chirp expects | What we found |
|---|---|---|
| `place_id` | A number | One id only. A list gives 0 posts |
| `hashtag_id` | A number | One id only. A list gives 0 posts |
| `q` | Text | Whole words, in any case and order, and all must be there. Doesn't search hashtags or authors |
| `since` | Unix seconds | Inclusive. ISO text and milliseconds don't work |
| `until` | Unix seconds | Inclusive. ISO text and milliseconds don't work |
| `min_likes` | A number | Uses the real likes, which the answers hide |

**The proof for `min_likes`:** of the first 20 posts of `place_id=159`, 17 have 100 likes or more, 12
have 1,000 or more, and 8 have 5,000 or more. The answers to these searches still say 0 likes.

**How we looked for filters:** Chirp ignores unknown names without an error, so we had to compare posts.
- We sent `place_id=159` with up to 100 guessed names in one request, and compared the posts with those
  of `place_id=159` alone. No change rules out every name in the group. A change means one is real, and
  then we sent the names one by one.
- We tried 288 names, most with the values 999999, 1, 0, -1, "zzz", "asc", true, false and [1].
- A control with `since` hidden in a large group was detected.

**Without effect:** names for a user or author (such as `user_id` and `author_id`), sorting, page size,
page or offset, other counters, media or verified, language, and location.

A filter with a name we didn't guess can still exist.

## Paging and cursors

- **20 posts per page,** newest first.
- **A search stops after 100 posts,** in every search that had more. The 5th page has an empty cursor.
- **To get older posts,** repeat the search with `until` set to the time of the last post. It gave 19
  new posts, 1 repeated one, and more pages.
- **A cursor belongs to its session.** It is base64 JSON with a query hash, the offset, a signature,
  and the start of the session token. So our API continues a search on the same session, and keeps the
  token when it renews one.

## Limits

From the `ratelimit-*` headers:

| Scope | Limit | Counts |
|---|---|---|
| `ip` | 90 per 60 s | Opening a session, lookups |
| `client` | 10 per 60 s | The three bot-check calls after opening a session, and searches |

`ratelimit-reset` always says 60, so it doesn't show when the count restarts.

**What is a "client"?** Not a session and not the key. Probably the IP address. We searched in three
browser windows within 4 seconds:

| Window | Time (UTC) | `ratelimit-remaining` |
|---|---|---|
| B: Chrome through proxy 7 | 18:38:42 | 6 |
| A: normal Chrome | 18:38:44 | 3 |
| C: new tab, same browser and IP as A | 18:38:46 | 2 |

- 6 is a fresh count: 3 bot-check calls and 1 search.
- A and C together used exactly 8 calls: two bot checks (6) and two searches (2). So **sessions share
  the count**, and opening more of them does not help.
- B was fresh at the same moment, so the limit is **not per key**.
- A and C share both an IP and a browser, so we can't tell which one is counted. We assume the IP.

**The proxies:** all ten work as HTTP proxies and show ten different addresses (0.4 to 2.5 s each).

## Fake answers

Chirp sometimes answers 200 with invented data: 5 posts with id 0, empty names and the date 1970, or an
empty page without a cursor. We think it is a trap for scrapers: a 403 or 429 would tell them to stop,
but this looks like a success, so they save bad data or think the results have ended. Our own API
passed it on in 5 of 9 searches before we checked for it.

It comes from Chirp itself: the traffic is HTTPS, so a proxy can't change it, and Chirp's own `decode`
gives the same.

**How to recognise it:** the `x-edge-score` header. Fakes had 8 to 21, real answers 46 to 63. The ids
are not enough, because an empty fake looks like a search without matches.

**When it happens,** besides a connection that doesn't look like a browser:

| Test | Result |
|---|---|
| 20 runs of 6 searches on a fresh session | The 6th was fake in all 20. With the 3 bot-check calls it is the 9th call, although the header says the limit is 10 |
| Searches about 0.1 s apart, without a gap | Fake from the 4th search, on 6 of 6 fast proxies |
| The same with a gap of 1 s | 3 of those proxies gave 5 real pages. The other 3 failed at the 4th or 5th, probably because of calls left over from an earlier test |
| 89 lookups in 44 s on one proxy | All real |
| 700 lookups in 15 s | 15 fake, so very fast lookups are faked too |
| Repeating a faked cursor | Fake after 10 and 30 s, real after 60 s (2 of 2) |

**What we do:** at most 8 calls per minute per proxy, 0.5 s between searches on one proxy, and a check
of every answer. A fake one is retried on another proxy. With a cursor that is impossible, so the user
gets a 503 with `Retry-After: 60`, and the cursor still works then. The 0.5 s is a choice between 0.13 s
(fake) and 0.27 s (real), with some margin.

## Can we reach the targets?

**Calculated,** with 10 proxies:

| | Limit | Target | Result |
|---|---|---|---|
| Lookups | 10 x 90 = 900 per minute, or 15 per second | 20 | Fine for about 45 seconds, then too slow without lookup reuse |
| Searches | 10 x 8 = 80 per minute, or 1.3 per second | 5 | Only the first 50 different searches: each proxy has 5 left after its bot check |

The bot checks also count in those 80 calls, so 1.3 searches per second is the most we can keep up. 5
**different** searches per second can't be kept up with these limits. Repeated searches come from our
cache.

**Measured on the real Chirp (22:42),** for 60 seconds, every request different, so nothing came from
the cache:

| | Sent | Answered | Rate | OK per 10 seconds |
|---|---|---|---|---|
| Lookups | 1200 at 20/s | 1043, the rest 429 | 17.4/s | 200, 200, 200, 195, 69, 179 of 200 |
| Searches | 300 at 5/s | 92, the rest 429 | 1.5/s | 48, 0, 0, 0, 0, 44 of 50 |

The 1.5 per second holds two bursts, one at the start and one after the limit restarted. Chirp sent 25
fake answers in that minute. None reached the user.

**The same lookups with lookup reuse (22:51):** 1200 of 1200 answered, 20 per second, with 832 calls to
Chirp instead of 1200. Lookups that share no beginning still stop at 15 per second.

## Fields we dropped, and why

| Chirp's field | What it seems to be | What we do |
|---|---|---|
| `ui`, `ab`, `experiment` | Layout name, variant and experiment name | Dropped: only for Chirp's own page |
| `rank` | A score between 0 and 1 | Dropped: we don't know what it measures |
| `trace`, `request_id`, `shard`, `took_ms` | Tracking ids, storage and timing | Dropped: internal |
| `link` | The path `/api/v1/export` | Dropped: a probable trap |
| `total` | Always 0, also in answers with 20 posts | `null` when there are posts, because 0 is wrong |
| `place.lat`, `place.lng` | Always 0 | `null`, because 0, 0 is in the ocean |
| `likes`, `replies`, `reposts`, `impressions` | Always 0, also in the browser | Kept as they are. `min_likes` shows that the real likes exist |

We also remove the `#` and `@` before names.

## Dead ends and mistakes

| What we tried or believed | What happened |
|---|---|
| The empty names come from our decoder | No. Chirp's own `decode` gave the same. It was the low `x-edge-score` |
| Loading the page first, waiting between requests, or using a proxy raises the score | None of them helped. The Chrome connection and headers did |
| The counters are 0 because Chirp doesn't trust us | No. They are 0 with a good score too, and in the browser |
| `min_likes` has no effect | Our mistake: we tested it with 1, and all 20 posts have more likes than that. A test value must be one that has to change the result |
| A lookup returns 3 places, 5 hashtags and 3 people | No. One answer had 8 places and another 7 hashtags. Only the 8 in total and the 3 people are real |
| Lookups are never faked | True at 2 per second on one proxy, not at 700 in 15 s |
| Opening more sessions raises the limit | No. Sessions on one address share the count |
| Searching the posts of a person | `q=<name>` gave 0 posts, although such people have written posts. `user_id`, `author_id` and similar names are ignored |
| Choosing the page size | The names we tried had no effect. We removed `limit` from our API |
| The first test of what a "client" is | Proved nothing: the searches were up to 4 minutes apart, so the counts had time to restart. We repeated it within 4 seconds |

**Blocked in the browser:** after a few lookups and "Load more" clicks, Chirp stopped answering. The
likely cause is the `client` limit: opening the page uses 3 of the 10 calls per minute, and reloading it
uses 3 more. Not confirmed, because we did not see the status.

## Still open

- **How does Chirp reject an old cursor?** We assume a 400 or 401. This is marked `GUESS` in
  `app/chirp/client.py`.
- **Is a "client" the IP address or the browser?** We assume the IP. See [Limits](#limits).
- **Are there more filters?** An unknown name gives no error, so we can't rule it out.

## Recorded files

Real answers from Chirp, in `tests/fixtures/`. They are in git because the key no longer works, so they
can't be recorded again, and because the tests need the first three. None holds the key or a proxy.

| File | What it holds | Used by |
|---|---|---|
| `recorded.json` | A lookup of `te`, and the first and last page of #tennis, still encoded | `tests/test_recorded.py` |
| `bot_check.json` | One bot check: the script, the challenge and the right answers | `tests/test_botcheck.py` |
| `lookups.json` | 1151 lookups and their answers | `tests/test_lookup_reuse.py` |
| `raw/195316-home.json` | The home page, with the invisible link | Evidence for these notes |
| `raw/195321-app-js.json` | `/static/app.js`, which shows the endpoints and the bot check | Evidence for these notes |

The browser recording (`chirp.har`) stays out of git, because it contains the key.

`python -m scripts.explore PATH --name NAME --live` sends one request and saves the answer in `raw/`. It
removes the key, but not a session token, so check a new file before committing it.

## Timeline

| Time | What we did |
|---|---|
| 19:53 | First requests: the home page and `/static/app.js`. The key window started |
| 20:13 | Browser recording: one hashtag, 100 posts |
| 20:31 to 20:38 | What is a "client"? |
| About 20:40 | People in the lookup |
| 21:55 to 22:20 | Fake answers |
| 21:55 to 22:38 | Filters |
| 22:42 | Load test on the real Chirp |
| 22:49 to 22:52 | Lookup reuse, and the load test for lookups again |
| About 22:53 | The key window ended |
