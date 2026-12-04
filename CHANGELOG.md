# Changelog

All notable changes to CancerPulse are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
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
- The README says that CancerPulse measures attention to pages, says nothing about anyone's
  health and is not medical advice, states the 90-view threshold of the country figures, and
  names the bodies it is independent of.

### Earlier
- The project skeleton: the `cancerpulse` package (version 0.0.1) with a smoke test, the README,
  the Apache-2.0 license, a draft citation file, and continuous integration (ruff and pytest on
  Python 3.12 for each push to main and each pull request; Python 3.10 to 3.13 when started by
  hand).
