# Method (draft)

**Draft for release 0.1.0 (not released).** Sources and their terms are quoted in
[sources.md](sources.md); the topic set is described in [topics.md](topics.md); the tables in
[schema.md](schema.md).

## 1. What is measured

**Attention** here means how often people opened a Wikipedia article about a cancer, a
screening test or a treatment, each day, in each language edition, and, where Wikimedia's
privacy-protected release allows, from each country. It is a measure of **information seeking on
Wikipedia**. It is not a measure of illness, risk, screening uptake or treatment use, and it
says nothing about any reader's health. CancerPulse holds no data about readers.

## 2. Topics

Topics are Wikidata items, so one topic can be followed in every language that has an article
on it ([topics.md](topics.md)). The set is frozen for each release (`data/topics/v1/`) after a
person reviews every row a language model drafted; changes between releases are listed in the
changelog. Language is the main axis: a series is one topic in one Wikipedia, and the 23
Wikipedias with 100 or more topics are the core for comparisons across languages.

## 3. Daily views by language

- **Source:** the Wikimedia Analytics API, per article, daily, `all-access`, agent `user`
  (people; Wikimedia labels self-identified bots `spider` and detected automated traffic
  `automated`, and both are left out).
- **Span:** from 2015-07-01, the API's first day, to the last full day before the fetch.
- **Counts are exact.** Days the API leaves out inside a series are zeros (the API omits zero
  days). A series starts on its first day with views; before it there is no row. A topic with no
  article in a language has no series there.
- **Titles.** A series counts views of the article's current title. Articles whose views start
  more than 30 days after 2015-07-01 may have been renamed inside the span: for them the move log
  is read, and when a move into the title is found, the old title's views are joined (before the
  move they were the article's; after it, the old title is a redirect whose readers reach the
  article; NewsAttention's method). For version 0.1.0 every late series of the 23 core
  Wikipedias was checked (1,240 series: 163 renamed, with 173 joins of 170 old titles; 712 with
  no rename found; 365 new pages); late series in other Wikipedias were not. Each old title
  of a series counts once: an article moved into its present title twice is listed twice in
  the move log, and version 0.1.0 added three such old titles twice (corrected in 0.1.1; the
  changelog names the three series). The weekly update asks for the old titles' new days as it does for the series',
  so a renamed series carries them on every day. `series.rename_check`
  gives each series' finding. A series that starts on time is not checked: an article renamed
  later whose present title already had a few readers before the move keeps only those readers
  before it (120 of the 2,218 core series that start on time step up eight times or more within
  two months; some may be such renames, and a check for them is planned). Views through other
  redirects (other spellings) are not added: the pilot measured them at 1.3% of English views for
  breast cancer and 2.1% for lung cancer.
- **Not language editions.** Abstract Wikipedia renders its pages from Wikidata; its series are
  left out.
- **One call per series.** A per-article call returns the whole span, so the backfill costs one
  call per article and language, and each week's update one more.
- **The denominator:** each Wikipedia's daily total views (agent `user`) from the API's
  aggregate, in `totals_daily`, so that a topic's share of a language's reading can be followed;
  for the 23 core Wikipedias also the views the API classes as `automated`, from 2020-04-29. Every
  day of every series has its Wikipedia's total, except the days listed in `data/known_gaps.csv`
  (14 small Wikipedias on 2021-10-17, where the API lists no total; asked again, it answered
  404): no row there, never a zero.

## 4. Daily views by country

- **Source:** Wikimedia's differentially private `country_project_page` files from 2023-02-06,
  used **as published**: the noise is never removed, missing rows are never treated as zeros and
  nothing is filled in. The files are read where another project of the same maintainer already
  keeps them, without changing them; a day missing there is fetched only when it is absent there.
- **Threshold.** A page appears for a country, project and day only when its noisy count passed
  the release threshold: **90 views** for lower-risk countries, 550 and 1,000 for medium and
  higher-risk countries (published from 2024-02-15). The README says rows "with >90 pageviews"
  are released; the files hold rows of exactly 90, which are kept as published. This threshold
  is stated with every country figure (`release_threshold` on every row). Rare cancers, small
  languages and small countries mostly fall below it: the table is thin.
- **The historical sets** (2015 to 2023, thresholds 3,500 and 450) stay out.
- **Known gaps:** United States rows from 2023-02-06 to 2023-09-19 and seven days in 2023 come
  from a smaller rebuild; the file for 2026-11-08 was empty when published.
- **Not comparable with the language counts.** Country figures count unique views per device,
  with noise; the language counts count all views. The two are never added or subtracted.
- Countries on the Country and Territory Protection List's "not published" class never appear.

## 5. The calendar

US awareness months (presidential proclamations), USPSTF final recommendations on cancer and FDA
oncology approval notices from July 2015 on, each with its date, its name as the source gives it
and a link to the source's own page; see [calendar.md](calendar.md). No text of these pages is
copied beyond names. Each event is linked to the topics its name (or notice) names. World Cancer
Day is recorded only when a US federal page names it with its date; none was found.

## 6. No people

A table of public figures' announced diagnoses was considered and is not part of release 0.1.0.
Its rules stay in the code (only diagnoses the person made public themselves, stated with a
citation in the person's own Wikipedia article, of adults; only an id, the cancer as stated, a
date and links), and no person is collected.

## 7. Updates

Daily rows, released weekly: on Tuesdays a job on the maintainer's computer fetches the new days,
rebuilds the tables and the pack, checks them and opens a pull request on the dataset
([automation.md](automation.md)). A day's language counts are fetched once; corrections are
announced in the changelog.

## 8. Limits

- Page views reflect who reads Wikipedia and how they reach it. Changes in search engines, in
  answers shown before a click, in Wikipedia's apps and in Wikimedia's bot detection can move the
  counts without any change in interest.
- **Known breaks in bot detection.** Wikimedia changed how it tells people from automated
  traffic in mid-March 2025 (no exact day is published; 2025-03-15 stands for it), on 2026-06-20
  (the first day of its re-processing of past days with its new system, KAPOW) and on 2026-10-26
  (KAPOW's deployment) ([sources.md](sources.md#9-wikimedias-change-in-bot-detection-2026)). The
  sum of the 23 core Wikipedias moves little, but single Wikipedias do not: net of season, at
  2026-06-20 the median step is 0.963 and 10 of 23 fall below 0.95 (Catalan 0.67, Armenian
  0.69); at 2026-10-26 the median is 0.938 and 12 fall below 0.95 (Catalan 0.35); at 2025-03-15
  the median is 0.943 and 12 fall below 0.95. The topic series step by other amounts than the
  totals, so shares step too. `known_breaks.csv` gives each date's sources and the step in each
  core Wikipedia; do not compare a language across these dates without allowing for them.
- Languages are not countries. A language's counts mix readers from many places.
- Wikidata's codes and sitelinks contain errors; the topic set is reviewed by hand at each
  release, and its exclusion list is published.
- The calendar is US-centred (its public sources are US agencies) and incomplete.

## 9. An explorer (optional)

A small web page could show, for a chosen topic, its daily views in a few languages with the
calendar's events marked on the time axis, and, separately and labelled as noisy and
thresholded, the countries where the page passed the 90-view threshold that day. It would read
the released files only, link every event to its source, carry the "not medical advice"
notice, and not mimic Wikipedia's look. It is not needed for release 0.1.0.
