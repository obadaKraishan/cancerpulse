# Changelog

All notable changes to CancerPulse are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- The Kaggle folder's metadata carries the page's settings the command line can send: the
  description with each paragraph and list item on one line, the sources, the update frequency
  (monthly), each file's description and its columns' descriptions (81 columns in nine CSV
  files), and the page's visibility (public). The folder holds no cover image: a metadata update
  would send it cropped at fixed pixels, so the cover is set by hand on the website.
- The day check: after its calls, `cancerpulse update` says whether the span's last day came
  back for every call, for none or for some (the series' views, each Wikipedia's total and the
  core Wikipedias' automated totals, each series judged against its own day before when it had
  20 or more views then). On none or some it stops with exit code 75, no table is built, and it
  records the window once (`unpublished/<window>.json` next to the stored answers): the window
  then counts only up to its published day, so the next run asks for the missing days again and
  the tables can never hold a zero for a day the API had not published. The thresholds and the
  704 stored days they were measured on are in `docs/automation.md`.

### Changed
- Documents: the data card of version 0.1.0 (`docs/data-card.md`), how versions are published and
  what the maintainer checks before merging a weekly pull request (`docs/publish.md`), and the
  method and the topic set as released (rename checks, provenance, the series left out, the
  totals' automated views and known gaps, the known breaks).
- The Zenodo DOI of the code and documents (all versions, 10.5281/zenodo.24867909; version 0.1.0,
  10.5281/zenodo.24867910) in the README, the citation file, the data card and the Kaggle
  description.

### Fixed
- A weekly version's card is written for release. The weekly build passes `--final`, and
  `release build` refuses a draft card when the previous pack's card is final. Version 0.1.1 was
  first delivered with a draft card; its card was corrected in the pull request before the merge,
  and no data file changed.
- The field text of `series.last_day` names no version and no date: the span's last day is in
  `manifest.json` (`span.end`) and on the data card. `fields.csv` and the workbook's Fields sheet
  carry the new text from version 0.1.2.

## [0.1.0] - 2026-12-05

The first release: the dataset on Hugging Face (https://huggingface.co/datasets/obadakr/cancerpulse,
tag `v0.1.0`) and a copy on Kaggle (https://www.kaggle.com/datasets/obadakraishan/cancerpulse).
392 topics in 5,892 article series in 209 Wikipedias, daily from 2015-07-01 to 2026-12-03; the
thin country table from 2023-02-06; 613 calendar events. Data CC0 1.0, code Apache-2.0.

### Added (the first version's data)
- One lock for every Wikimedia client on the maintainer's computer (`WIKIMEDIA_LOCK_FILE`, a
  `flock` held for one request, with a shared next-allowed time), Analytics calls at least 1.05 s
  apart across all of this project's processes, and a quiet window on Mondays from 10:30 to 13:00
  Central in which batches do not start.
- The topic review: a workbook for the maintainer and `cancerpulse review apply`, which freezes a
  topic set. Topic set v1: 398 topics (361 cancers, 13 screening tests, 22 treatments, 2
  vaccines in the new `prevention` kind) in 5,954 series; named drugs wait for 0.2.0.
- The backfill (`cancerpulse backfill totals|views|titles|check`): daily views of every series
  from 2015-07-01 and each Wikipedia's daily totals, written once by id, resumable, with a
  progress file; a check that each title is still an article.
- Rename checks for series that start late, within a cap on calls (`cancerpulse renames`).
- The thin country table, read in place from the daily country files (`cancerpulse country`).
- The calendar for the whole span (`cancerpulse calendar`): 48 US awareness months, 17 USPSTF
  final recommendations and 548 FDA oncology approval notices.
- The step in views around a day, for the 2026 change in Wikimedia's bot detection
  (`cancerpulse shift`).
- The release tables with row models, Arrow schemas, a builder and a validator
  (`cancerpulse tables`, `cancerpulse validate`).
- The release pack, built and checked locally (`cancerpulse release build|check`): Parquet and
  yearly CSV files, start-here files, a draft data card, the licenses, the field list, a
  manifest and a drawn cover.
- The weekly update (`cancerpulse update`) and a description of the weekly job
  (`docs/automation.md`); the job is not switched on.

### Added (the fixes before release)
- `series.rename_check` gives each series' rename finding (`renamed`, `no_rename_found`,
  `new_page`, `not_checked`, `not_late`); every late series of the 23 core Wikipedias is checked
  (1,240), and 173 old titles of 163 renamed series are joined.
- `totals_daily.views_automated`: the views the API classes as automated, for the core
  Wikipedias from 2020-04-29; the weekly update fetches them too.
- `data/known_gaps.csv` lists the days a source lists no row; `validate` checks that every day of
  every series has its Wikipedia's total, except those days.
- `known_breaks.csv`: the days Wikimedia changed its bot detection (2025-03-15, 2026-06-20,
  2026-10-26), with Wikimedia's sources and the step in each core Wikipedia's totals and topic
  series.
- The start-here files hold one row per topic and month (English views, views in all Wikipedias,
  English Wikipedia's monthly total), with a sheet that explains each column.
- The covers, drawn from the tables (`cancerpulse cover`), and the Kaggle folder
  (`cancerpulse release kaggle`).
- A test that breaks each rule of `validate` and of `release check`.

### Added (earlier)
- A logged, polite HTTP client ported from NewsAttention (one request at a time, the project's
  User-Agent, back-off on 429 and 5xx from 5 s, `maxlag=5`, a stop on 403, caps on calls and
  bytes), with every request written to `data/usage_log.csv`.
- Readers ported from NewsAttention: per-article page views, Wikimedia's differentially private
  country files and Wikidata (titles, sitelinks, entities); a query helper for the Wikidata
  Query Service; and a Wikipedia helper for interlanguage links, redirects and the move log.
- The topic set (`data/topics/`): 363 cancers chosen by their ICD-10, ICD-10-CM or ICD-11
  malignant-neoplasm codes, 21 screening tests and 24 treatments from a seed list, and 32 named
  drugs as an option, with their articles in 207 Wikipedias.
- A pilot (20 topics in 10 Wikipedias, 2015-07-01 to 2026-12-03, and the country files for three
  days) whose summary holds aggregates only.
- The calendar's parsers (presidential proclamations, USPSTF recommendations, FDA approval
  notices) and a 20-event sample (`data/calendar/sample.csv`).
- Pydantic models, frozen and refusing unknown fields, for topics, calendar events and (schema
  only) public figures' announced diagnoses; every row carries provenance.
- Documents: prior art, sources and their terms, the topic set, schema and method drafts, the
  calendar, and the provenance of the ported code.
- The command line: `get`, `get-list`, `log-call`, `wdqs-probe`, `topics`, `pilot`,
  `calendar-sample`.

### Changed
- The pack's layout: Parquet is the main format; the daily tables' CSV copies are gzipped, one
  file a year, with no time in the gzip header, and a file whose rows did not change is carried
  over from the previous pack byte for byte. Kaggle gets one plain CSV per table.
- Series in Abstract Wikipedia (not a language edition) are left out of the release.
- The weekly job delivers a draft pull request with its own pull-request token; it needs no
  approval file.
- Provenance: the 359 topics the ICD-code rule chose are labeled `rule_selected` (selected by a
  fixed rule from Wikidata's human-edited items; no language model chose them) instead of
  `human_written`, in `data/topics/v1/topics.csv`, its `review_counts.json` and the first build's
  `data/topics/topics.csv`. The set itself does not change; the 39 reviewed seed rows stay
  `llm_drafted_human_validated`.
- Documents: the schema, the method, the topic set, the calendar and the sources describe the
  first version; the unverified sentence on the country files' license is dropped (the dumps
  license page covers them); the README says the data will be CC0 1.0 and that no people are
  collected.
- The README says that CancerPulse measures attention to pages, says nothing about anyone's
  health and is not medical advice, states the 90-view threshold of the country figures, and
  names the bodies it is independent of.

### Earlier
- The project skeleton: the `cancerpulse` package (version 0.0.1) with a smoke test, the README,
  the Apache-2.0 license, a draft citation file, and continuous integration (ruff and pytest on
  Python 3.12 for each push to main and each pull request; Python 3.10 to 3.13 when started by
  hand).
