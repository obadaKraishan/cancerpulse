# Schema (draft)

**Draft, 2026-12-04, for review before release 0.1.0.** Tables are released as CSV (UTF-8, one
file per table and year where a table is large) and Parquet with the same columns. Dates are
UTC days (`YYYY-MM-DD`). Wikidata ids (`Q…`) are the topic keys; `project` is a Wikipedia in
Wikimedia's form (`en.wikipedia`); `country` is an ISO 3166-1 alpha-2 code.

**Not medical information.** Every table counts how often Wikipedia articles were read. None of
them says anything about anyone's health.

## 1. `topics`: what is followed

One row per Wikidata item. Key: `qid`.

| Column | Type | Meaning |
|---|---|---|
| `qid` | string | Wikidata item id |
| `kind` | `cancer` / `screening` / `treatment` / `drug` | |
| `label_en` | string, empty when none | Wikidata's English label |
| `en_title` | string, empty when none | the English Wikipedia article |
| `icd10`, `icd10cm`, `icd11` | `\|`-separated codes | the malignant-neoplasm codes that selected the item |
| `wikipedias` | integer | Wikipedias with an article on the item when the set was built |
| `selected_by` | `icd10_c` / `icd10cm_c` / `icd11_malignant` / `seed_list` | the rule that chose it |
| `provenance`, `model` | | who wrote the row (four values; the model's name for model-touched rows) |

## 2. `series`: one article in one Wikipedia

Key: (`qid`, `project`).

| Column | Type | Meaning |
|---|---|---|
| `qid`, `project` | | |
| `title` | string | the article's title when fetched |
| `page_id` | integer | the article's page id |
| `first_day`, `last_day` | date | the days fetched; outside them nothing is known |
| `first_day_with_views` | date, empty when none | the first day with at least one view |
| `joined` | boolean | the page was renamed inside the span and its old titles' views are joined |
| `old_titles` | `\|`-separated titles | the old titles joined, from the move log |

## 3. `views_language_daily`: daily views by topic and language

Key: (`qid`, `project`, `date`). Source: the Wikimedia Analytics API, per article, `all-access`,
agent `user`. **Exact counts.**

| Column | Type | Meaning |
|---|---|---|
| `date`, `qid`, `project` | | |
| `views` | integer ≥ 0 | views of the article's title (and its old titles after a move) |
| `views_with_redirects` | integer ≥ 0, optional | also the views that arrive through other redirects (only if the maintainer keeps this measure) |

Days between `first_day` and `last_day` without an item in the API's answer are **0** (the API
omits zero days); days outside that range have no row. A topic with no article in a Wikipedia
has no rows there: never zeros.

## 4. `views_country_daily`: daily views by topic and country

Key: (`qid`, `project`, `country`, `date`). Source: Wikimedia's differentially private
`country_project_page` files. **Noisy counts, used exactly as published.**

| Column | Type | Meaning |
|---|---|---|
| `date`, `qid`, `project`, `country` | | |
| `views_dp` | integer | the published noisy count (`gbc`; `private_count` in the 2017–2023 set) |
| `release_threshold` | integer | the threshold the row passed: **90** (lower-risk countries, from 2023-02-06), 550 or 1,000 (medium and higher risk, from 2024-02-15), 450 (2017-02-09 to 2023-02-06) or 3,500 (2015-07-01 to 2017-02-08) |
| `dataset` | `current` / `historical` / `historical_pre_2017` | which release the row comes from |

**A missing row is not a zero.** A page appears for a country, project and day only when its
noisy count passes the release threshold (above 90 views for lower-risk countries in the current
set), so rare cancers and small countries are mostly absent. Rows are never filled in and the
noise is never removed. Countries on Wikimedia's "not published" list never appear.

## 5. `calendar`: events that may move attention

Key: `event_id`. Dates, names and links only.

| Column | Type | Meaning |
|---|---|---|
| `event_id` | string | `<kind>-<date>-<slug of the name>` |
| `kind` | `awareness_month` / `awareness_week` / `awareness_day` / `guideline` / `approval` | |
| `name` | string | the name as the source gives it |
| `start`, `end` | date | the day, or the first and last day of a month or week |
| `country` | ISO code, empty for worldwide | |
| `body` | string | who set or published it |
| `source_url` | URL | the primary page |
| `source_date` | date | the date the source gives (signing, publication, notice) |
| `retrieved` | date | when the page was read |
| `topics` | `\|`-separated Wikidata ids | the topics it concerns |
| `provenance`, `model` | | |

## 6. `public_figures` (optional; schema only, nothing collected)

Key: (`person_qid`, `made_public`). A diagnosis enters only if the person made it public
themselves, their own Wikipedia article states it with a citation, and they were an adult then.

| Column | Type | Meaning |
|---|---|---|
| `person_qid` | string | the person's Wikidata id |
| `cancer_as_stated` | string | the cancer in the article's words |
| `made_public` | date | the day it was made public |
| `article_url` | URL with `oldid` | the person's article at the revision read |
| `citation_url` | URL | the source the article cites |
| `self_disclosed`, `adult_when_made_public` | boolean, always true | the rules, checked on every row |
| `topic_qid` | string, optional | the topic it maps to |
| `provenance`, `model` | | |

Nothing else about the person's health is recorded.

## Update cadence and versions

- Daily rows, released weekly (as NewsAttention does): a job fetches each new day once its data
  are complete and publishes a new version each week.
- Each release is versioned (0.1.0, then 0.1.1 …); a day's language counts are fetched once, after
  the API has loaded them, and are not revised unless a correction is announced in the changelog.

## Licenses (proposed)

| Table | License | Why |
|---|---|---|
| `views_language_daily`, `views_country_daily`, `series` | CC0 1.0 | both sources are CC0 ("Data provided by the API is available under the CC0 1.0 license"; "All Analytics datasets are available under the Creative Commons Zero (CC0) public domain dedication") |
| `topics` | CC0 1.0 | Wikidata's structured data is CC0 |
| `calendar` | CC0 1.0 | dates, names and links from US public-domain pages (Federal Register, FDA, AHRQ/USPSTF); no page text |
| `public_figures` | CC0 1.0, if it is ever released | facts and links; no article text |
| the code | Apache-2.0 | |
