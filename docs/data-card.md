<!-- The data card of version 0.1.0 as published on Hugging Face (https://huggingface.co/datasets/obadakr/cancerpulse), without its front matter (the license, tags and configurations). `cancerpulse release build` writes the card from the tables; this copy is for reading here. -->

# CancerPulse 0.1.0

![CancerPulse: daily English Wikipedia views of the most-read cancer articles](../assets/cancerpulse_cover.png)

**Not medical advice.** CancerPulse counts how often Wikipedia articles about cancers, screening
tests, treatments and vaccines were read, each day and in each language, from 2015-07-01 to
2026-12-03. It measures attention to pages, not health: it says nothing about illness, risk,
screening or treatment, holds no data about readers, and collects no people.

## Start here

- **`00_start_here.csv`**: one row per topic and month (54,096 rows), with the
  views of the topic's English Wikipedia article, the views of its articles in every Wikipedia
  together, and English Wikipedia's total views that month beside them. It opens in Excel or
  any spreadsheet and is made for charting a topic over time.
- **`00_start_here.xlsx`**: the same rows, with a sheet that explains each column, the calendar
  and the fields of every table.
- **The last month is partial**: December 2026 holds 3 days (the `days`
  column gives each month's days), so its low total is not a drop.
- **`fields.csv`** explains every column of every file; **`known_breaks.csv`** lists the days
  Wikimedia changed its bot detection, with the step in each of the 23 core
  Wikipedias, those with articles on 100 or more topics (`series.core`): Arabic, Armenian, Catalan, Chinese, Dutch, English, Finnish, French, German, Hebrew, Indonesian, Italian, Japanese, Korean, Persian, Polish, Portuguese, Russian, Serbian, Spanish, Turkish, Ukrainian, Vietnamese.
- The daily tables hold up to 2 million rows a year, more than a spreadsheet's 1,048,576:
  read them with R, Python or a database. In Python:

```python
from datasets import load_dataset
topics = load_dataset("obadakr/cancerpulse", "topics", split="train")
views = load_dataset("obadakr/cancerpulse", "views_language_daily", split="train")
```

or `pandas.read_parquet("hf://datasets/obadakr/cancerpulse/data/topics.parquet")`; in R,
`arrow::read_parquet()` on a downloaded file.

## What is in it

| Table | Rows | What a row is |
|---|---|---|
| `topics` | 392 | a Wikidata item: 355 cancers, 13 screening tests, 22 treatments, 2 vaccines |
| `series` | 5,892 | an article on a topic in one Wikipedia (209 Wikipedias) |
| `views_language_daily` | 19,460,445 | views of a series on a day (exact; agent `user`) |
| `totals_daily` | 825,801 | all views of a Wikipedia on a day (the denominator); `automated` views too for the 23 core Wikipedias |
| `views_country_daily` | 206,247 | a series, a country and a day where Wikimedia's noisy count passed the **90-view** threshold (thin) |
| `calendar` | 613 | a dated US event: awareness month, USPSTF final recommendation, FDA approval |

Files: Parquet in `data/` (25.6 MB; `views_language_daily` one file a
year), the main format, which the configurations above read. CSV copies in `csv/`: the three
daily tables gzipped, one file a year (`csv/<table>/<table>-<year>.csv.gz`,
75.8 MB), and `topics`, `series` and `calendar` plain
(1.0 MB). `manifest.json` lists every file with its rows, size and SHA-256.

## How it was made

- **Topics** (set v1): 398 topics were frozen after the maintainer's
  review (of the 47 seed rows, 37 kept and 10 dropped; 2 vaccines added; the 6 exclusions confirmed; 2 doubtful items excluded); **392 are released**. Cancers are the items with a
  malignant-neoplasm code (ICD-10 chapter C, ICD-10-CM C, ICD-11 2A to 2D) and at least one
  Wikipedia article; screening tests, treatments and two vaccines come from a reviewed seed
  list. Topics with series in fewer than 5 Wikipedias are kept and flagged. Named drugs wait for
  a later version.
- **Provenance:** 353 topics are `rule_selected`:
  selected by a fixed rule from Wikidata's human-edited items; no language model chose them. 39 are
  `llm_drafted_human_validated`: a language model drafted these rows (a name and its Wikidata item), and the maintainer checked each one; the rows hold Wikidata's facts, and no text a
  model wrote ships (https://github.com/obadaKraishan/cancerpulse/blob/main/docs/licenses.md).
- **Series left out:** 61 series whose Wikidata sitelink led to a redirect
  (42) or to no page (19) when checked on 2026-12-04, as redirect
  views are not added; and 1 series in Abstract Wikipedia, which
  renders its pages from Wikidata and is not a language edition. Topics left without a series:
  Q5446463 (Fibroepithelioma of Pinkus: its article is a redirect); Q7131354 (Panmyelosis: its article is a redirect); Q7315926 (Respiratory tract neoplasm: its article is a redirect); Q18554919 (Bone cancer: its article is a redirect); Q18967342 (African cutaneous Kaposi sarcoma: its article is a redirect); Q55786375 (diffuse astrocytoma: its article is a redirect).
- **Language series:** the Wikimedia Analytics API, per article, daily, all access, agent
  `user`, from 2015-07-01. A series starts on its first day with views; inside it, a day the
  API did not list is 0.
- **Renamed articles:** of the series whose views start after 2015-07-31, the
  1,240 in the 23 core Wikipedias were checked in the move log: 163
  were renamed (their old titles' views are joined), 712 show no
  rename and 365 are new pages. The other Wikipedias' 1,395
  late series were not checked (`series.rename_check`).
- **Totals:** each Wikipedia's daily views (agent `user`), to read a topic's share; for the 23
  core Wikipedias also the views the API classes as `automated` (from 2020-04-29).
- **Country table:** Wikimedia's differentially private `country_project_page` files from
  2023-02-06, used as published. A row exists only when the noisy count passed the release
  threshold: **90 views** for lower-risk countries (550 or 1,000 for medium and higher-risk
  ones). Wikimedia's README for these files says pages with more than 90 views are released; the files hold counts of 90 or more (2,017 rows are exactly 90), and the table keeps
  them as published. **A missing row is not a zero**; noise is never removed and nothing is
  filled in. Over 1,393 days, 1,191 of the topic set's 5,954 series (5,892 released) ever had a country row; on a median day 111 did.
- **Calendar** (read on 2026-12-04): 48 US awareness months, 17 USPSTF final recommendations on cancer and 548 FDA oncology approval notices, each with its source; dates, names and links only. **Awareness months come only from presidential proclamations**: there is none in 2026 and one in 2025. A month is still observed without a proclamation, so its absence here is not the absence of the observance. FDA's notices from 2023-01-19 come from FDA's page; earlier ones from copies of FDA's own pages, a Wayback Machine capture of 2023-01-21 (163 events), FDA's Archive-It capture of 2020-12-19 (133) and the 2017 Wayback capture FDA links (40); `read_from` names each capture with its time. FDA's former page listed hematology approvals too: 81 events link to no topic and are kept as listed. The calendar is refreshed in maintenance sessions, not by the weekly update; recurring observances from a US federal list wait for a later version. Every row is `rule_selected`:
  chosen by fixed rules from US federal pages, with names and dates as the sources wrote them; no model wrote them.

## Known breaks

Wikimedia changed how it tells people from automated traffic at three points, and daily human
views step down at them. **2025-03-15** stands for mid-March 2025 (Wikimedia gives no exact
day); **2026-06-20** is the first day of Wikimedia's re-processing of past days with its new
bot detection, KAPOW; **2026-10-26** is KAPOW's deployment. The sum of the 23 core Wikipedias moves little (net of season, 0.941 at 2025-03-15, 0.972 at 2026-06-20, 0.980 at 2026-10-26), but single Wikipedias do not. Net of season, at 2026-06-20 the median step is 0.963 and 10 of 23 fall below 0.95 (Catalan 0.67, Armenian 0.69, Chinese 0.78, Serbian 0.82, Finnish 0.88); at 2026-10-26 the median step is 0.938 and 12 of 23 fall below 0.95 (Catalan 0.35, Armenian 0.66, Vietnamese 0.77, Dutch 0.78, Finnish 0.81); at 2025-03-15 the median step is 0.943 and 12 of 23 fall below 0.95 (Armenian 0.68, Chinese 0.75, Catalan 0.83, Persian 0.84, Korean 0.86). The topic series step by other amounts than the totals (Catalan 0.53, Persian 1.26 at 2026-06-20), so a topic's share of its Wikipedia steps too.

**Do not compare a language across these dates without allowing for them**, for example
against the same days a year earlier. `known_breaks.csv` gives, for each date and core
Wikipedia, what changed with Wikimedia's sources, the step in the Wikipedia's totals and the
step in this dataset's articles, raw and net of season.

## What an absent row means

- **`views_language_daily`:** inside a series (from `series.first_day` to `series.last_day`)
  every day has a row, and 0 is a day the API listed no views. Before its first day there is
  no row: the API listed no views for that title then. Every series with views runs to the
  span's last day (2026-12-03): when an article's views stop earlier (the page was moved,
  merged or deleted, or nobody read it), the days after its last views are 0, because the API
  listed none, and there is no row after `series.last_day`. The series' first day and
  `rename_check` tell whether the page existed under that title.
- **`totals_daily`:** one row per Wikipedia and day. No row on 2021-10-17 for 14 small Wikipedias (als, bcl, br, bs, fiu-vro, gan, inh, jv, lij, mn, mnw, ny, pa, su): the API lists no total for that day (asked again on 2026-12-05, it answered 404), so those days have no denominator. `views_automated` is empty
  outside the core Wikipedias and before 2020-04-29.
- **`views_country_daily`:** a missing row means the day was below the threshold or had no
  file (2026-11-08 was empty when published; days after the newest file read): never a zero.
- **`00_start_here.csv`:** an empty cell means no series row that month, never 0.
- **`calendar`:** an event that is not listed may still have happened (see above).

## Read with care

- **Attention to pages, not health.** Page views follow search engines, apps, news and bots.
- **Redirects are not added.** Readers who arrive through another title (a redirect) are not
  counted in a series; the pilot measured 1.3% of English views for breast cancer and 2.1% for
  lung cancer.
- **Renames were checked only for series that start late** (after 2015-07-31). An article
  renamed later in the span, whose present title already had a few readers before the move, is
  not checked, and its earlier readers under the old title are not joined. 120 of the 2,218 core series that start on time step up eight times or more within two months; some of them may be such renames.
- **Languages are not countries**, and the country counts are noisy, thresholded and count
  unique views per device; never add or subtract them from the language counts. From
  2026-07-24 a few English items appear under two page ids on the same day (`page_id`); both
  rows are kept as published and must not be added.
- **The calendar is US-centred** (its open primary sources are US agencies) and incomplete.

## Updates

New days are added each week as a patch version (0.1.1, 0.1.2, …), proposed as a pull request
on this page and published when the maintainer merges it; only files whose rows changed are
replaced. Minor versions (0.2.0, …) are tagged and archived with the code.

## Licenses

Data: CC0 1.0. Code: Apache-2.0 (https://github.com/obadaKraishan/cancerpulse). See `LICENSES.md`.

## Citation

Kraishan, O. (2026). *CancerPulse: daily public attention to cancers, screening tests and treatments on Wikipedia* (Version 0.1.0) [Data set]. Hugging Face. https://huggingface.co/datasets/obadakr/cancerpulse. See also `CITATION.cff`.

The code and documents that build the dataset (no page-view table) are archived on Zenodo:
https://doi.org/10.5281/zenodo.24867909 (all versions).

Wikipedia and Wikimedia are trademarks of the Wikimedia Foundation. CancerPulse is an
independent project and is not endorsed by or affiliated with the Wikimedia Foundation.
