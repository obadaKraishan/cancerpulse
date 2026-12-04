# Provenance of the code

Parts of CancerPulse are ported from **NewsAttention**
(<https://github.com/obadaKraishan/newsattention>), Apache License 2.0, by the same author.

**Source commit:** `87073c9dc401f2724a555a5ebe5472cb7e4de99c` (dated 2026-12-01), the tip of
NewsAttention's `main` in the local clone when the port was made on 2026-12-04. NewsAttention
itself was not changed.

| CancerPulse file | From NewsAttention | Changes |
|---|---|---|
| `src/cancerpulse/client.py` | `src/newsattention/client.py` | The User-Agent names CancerPulse. The Wikidata Query Service is a family of its own (`wdqs`, at most 5 calls a session). A `session` group cap (1,500 calls) covers every family, and every byte received counts against the byte cap (500 MB), not only file downloads. Back-off starts at 5 s instead of 2 s. `get` can send an `Accept` header. |
| `src/cancerpulse/durable.py` | `src/newsattention/durable.py` | None. |
| `src/cancerpulse/pageviews.py` | `src/newsattention/pageviews.py` | Names only. |
| `src/cancerpulse/dpviews.py` | `src/newsattention/dpviews.py` | Names only. |
| `src/cancerpulse/wikidata.py` | `src/newsattention/wikidata.py` | `instance_of` and `class_info` replaced by a general `entities` (`wbgetentities` with any props) and `truthy_values` (item and string values by rank); `sparql` added for the Wikidata Query Service. |
| `src/cancerpulse/cover.py` | `src/newsattention/cover.py` | The PNG writer and the 5-by-7 pixel font are ported; the letters of the name and the drawing (three invented daily lines across a shaded month) are new. |
| `tests/conftest.py` | `tests/conftest.py` | The fixture for NewsAttention's command lock removed; CancerPulse's tests point the shared Wikimedia lock and the Analytics pacer at temporary files instead. |
| `tests/test_client.py` | `tests/test_client.py` | Adjusted to the changes above; tests for the session cap, the byte cap and the Accept header added. |
| `tests/test_readers.py` | `tests/test_readers.py` | Names only. |

New in CancerPulse (not ported): `src/cancerpulse/wikipedia.py` (interlanguage links, redirects,
move-log entries by title), `src/cancerpulse/cli.py` and the modules for the topic set, the pilot,
the shared lock (`lock.py`), the review, the backfill and the weekly update, the country table,
the calendar, the tables, their validator and the release pack. The shared lock follows the file
protocol of ChatTagCite's client (same author), so the two projects take turns.

The method for redirects and moved pages follows NewsAttention's `backfill.py` (`title_spans`,
`redirect_periods`, `plan_redirects`); see [topics.md](topics.md) for how CancerPulse adapts it.
