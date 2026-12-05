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
  is read (as many as the session's budget allows, most-read first), and when a move into the
  title is found, the old title's views are joined (before the move they were the article's;
  after it, the old title is a redirect whose readers reach the article; NewsAttention's method).
  `series` says which series were checked and which were joined. Views through other redirects
  (other spellings) are not added: the pilot measured them at 1.3% of English views for breast
  cancer and 2.1% for lung cancer.
- **One call per series.** A per-article call returns the whole span, so the backfill costs one
  call per article and language, and each week's update one more.
- **The denominator:** each Wikipedia's daily total views (agent `user`) from the API's
  aggregate, in `totals_daily`, so that a topic's share of a language's reading can be followed.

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
- **Bot detection changed in 2026.** Wikimedia classified more traffic as automated with a new
  system, deployed on 2026-10-26 and applied back to 2026-06-20 in the daily data the API serves
  ([sources.md](sources.md#9-wikimedias-change-in-bot-detection-2026)); an earlier change came in
  March 2025. Human views from those dates on are counted under the new rules. The change shows
  no sharp break on 2026-06-20: over the 23 core Wikipedias, the median daily `user` views of the
  28 days from that date were 0.945 times those of the 28 days before (0.972 for the same days a
  year earlier), and for this dataset's articles together 0.898 (0.905 a year earlier). The
  automated share of views stayed at about 26%. Long-run trends need this caution.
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
