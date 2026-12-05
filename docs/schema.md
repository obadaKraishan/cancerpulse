# Schema

**Release 0.1.0.** Six tables. Parquet (`data/`) is the main format; `views_language_daily`
is one Parquet file a year. CSV copies have the same columns: on Hugging Face the three daily
tables are gzipped, one file a year (`csv/<table>/<table>-<year>.csv.gz`), and `topics`, `series`
and `calendar` are plain (`csv/<table>.csv`); on Kaggle each table is one plain CSV file. Dates
are UTC days (`YYYY-MM-DD`). Wikidata ids (`Q…`) are the topic keys; `project` is a Wikipedia in
Wikimedia's form (`en.wikipedia`); `country` is an ISO 3166-1 alpha-2 code. In CSV, booleans are
`1` or `0`, lists are `|`-separated and an empty cell has no value. `fields.csv` in the pack lists
every column with its type, meaning, allowed values and license; the row models are in
`src/cancerpulse/schema.py`.

Beside the tables, the pack holds `00_start_here.csv` (one row per topic and month, with its
views in English Wikipedia and in all Wikipedias together and English Wikipedia's monthly total;
an empty cell means no series row that month), the same rows in `00_start_here.xlsx`, and
`known_breaks.csv` (the days Wikimedia changed its bot detection, with the step in each core
Wikipedia's totals and topic series).

**Not medical information.** Every table counts how often Wikipedia articles were read. None of
them says anything about anyone's health, and none holds people.

## `topics`: what is followed
Key: `qid`. One row per Wikidata item of the frozen topic set (`data/topics/v1/topics.csv`).

| Column | Type | Meaning |
|---|---|---|
| `qid` | string | Wikidata item |
| `kind` | `cancer` / `screening` / `treatment` / `prevention` | |
| `label_en`, `en_title` | string | Wikidata's English label; the English article |
| `icd10`, `icd10cm`, `icd11` | `\|`-separated codes | the malignant-neoplasm codes that chose a cancer |
| `wikipedias` | integer | Wikipedias with an article on the item in this release |
| `few_wikipedias` | boolean | fewer than 5 Wikipedias: kept and flagged |
| `selected_by` | `icd10_c` / `icd10cm_c` / `icd11_malignant` / `seed_list` | the rule that chose it |
| `provenance`, `model` | | `rule_selected` (selected by a fixed rule from Wikidata's human-edited items; no language model chose them) or `llm_drafted_human_validated` (a model drafted the seed row and a person checked it, with the model's name) |

## `series`: one article in one Wikipedia
Key: (`qid`, `project`).

| Column | Type | Meaning |
|---|---|---|
| `qid`, `project`, `title` | | the article's title when its views were read |
| `core` | boolean | one of the 23 Wikipedias with 100 or more topics |
| `status` | 200 / 404 | 404: the title had no views at all in the span |
| `first_day`, `last_day` | date | the series' rows run from its first day with views to the span's last day |
| `rows`, `total_views` | integer | days in the series and their sum |
| `late_start` | boolean | first day with views after 2015-07-31 |
| `rename_check` | `renamed` / `no_rename_found` / `new_page` / `not_checked` / `not_late` | what the move log showed for a series that starts late (`not_late`: starts by 2015-07-31, nothing to check; `not_checked`: late, outside the core Wikipedias) |
| `old_titles` | `\|`-separated | the old titles whose views are joined (a renamed series only) |

## `views_language_daily`: daily views by topic and language
Key: (`qid`, `project`, `date`). Source: the Wikimedia Analytics API, per article, daily,
`all-access`, agent `user`. **Exact counts.** A series' rows run from its first day with views to
the span's last day; days the API leaves out are **0**. Before the first day there is no row. A
topic with no article in a Wikipedia has no rows there. Old titles of a renamed article add their
views (before the move they were the article's; after it, readers reach the article through them).

## `totals_daily`: each Wikipedia's daily views
Key: (`project`, `date`). Source: the Analytics API's aggregate per Wikipedia, `all-access`,
agent `user` (`views`), and agent `automated` for the 23 core Wikipedias from 2020-04-29
(`views_automated`, empty otherwise). The denominator: a topic's share of a Wikipedia's reading.
Every day of every series has its Wikipedia's total, except the days listed in
`data/known_gaps.csv`, where the API lists none (14 small Wikipedias on 2021-10-17): no row, never
a zero.

## `views_country_daily`: the thin country table
Key: (`qid`, `project`, `country`, `date`, `page_id`). Source: Wikimedia's differentially private
`country_project_page` files, from 2023-02-06. **Noisy counts, used exactly as published.**

| Column | Type | Meaning |
|---|---|---|
| `page_id` | integer | the page the file counts (from 2026-07-24 a few English items appear under two pages on one day; both rows are kept) |
| `views_dp` | integer ≥ 90 | the published noisy count |
| `release_threshold` | 90 | the lowest release threshold (550 and 1,000 apply to medium and higher-risk countries) |

**A missing row is not a zero.** A page appears for a country and day only when its noisy count
passed the release threshold: **90 views** for lower-risk countries (Wikimedia's README says
more than 90; the files hold counts of 90 or more, and 2,017 rows are exactly 90). Rows are never filled in,
the noise is never removed, and these counts are never added to or subtracted from the language
counts (they count unique views per device, with noise).

## `calendar`: dated events
Key: `event_id`. Dates, names and links only (see [calendar.md](calendar.md)).

| Column | Type | Meaning |
|---|---|---|
| `event_id` | string | `<kind>-<date>-<slug of the name>` |
| `kind` | `awareness_month` / `guideline` / `approval` | (`awareness_week`, `awareness_day` reserved) |
| `name` | string | the name as the source gives it |
| `start`, `end` | date | the day, or a month's first and last day |
| `country`, `body` | | `US`; who set or published it |
| `source_url` | URL | the source's own page |
| `source_date`, `retrieved` | date | the date the source gives; when it was read |
| `topics` | `\|`-separated ids | topics the name or notice names |
| `read_from` | URL, may be empty | an archived copy of the source page it was read from |
| `provenance`, `model` | | `rule_selected`: chosen by fixed rules from US federal pages, with names and dates as the sources wrote them; no model wrote them |

## No people
A table of public figures' announced diagnoses was considered and is **not** part of 0.1.0. Its
model (`PublicFigureDiagnosis` in `src/cancerpulse/models.py`) stays, and no person is collected.

## Versions and cadence
Daily rows, released weekly: each week a job fetches the new days, rebuilds the tables and the
pack, checks them and opens a pull request on the dataset ([automation.md](automation.md)). Weekly
versions raise the patch number (0.1.1, 0.1.2 …); a new topic set raises the minor number.

## Licenses
Data: CC0 1.0 (page views: "Data provided by the API is available under the CC0 1.0 license";
country files: "All Analytics datasets are available under the Creative Commons Zero (CC0) public
domain dedication, unless otherwise specified"; Wikidata: CC0; the calendar: dates, names and
links from US federal pages). Code: Apache-2.0.
