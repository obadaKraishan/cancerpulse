# Method (draft)

**Draft, 2026-12-04, for review before release 0.1.0.** Sources and their terms are quoted in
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
on it ([topics.md](topics.md)). The set is fixed for each release and listed in `topics`;
changes between releases are listed in the changelog.

## 3. Daily views by language

- **Source:** the Wikimedia Analytics API, per article, daily, `all-access`, agent `user`
  (people; Wikimedia labels self-identified bots `spider` and detected automated traffic
  `automated`, and both are left out).
- **Span:** from 2015-07-01, the API's first day, to the last day whose data are complete.
- **Counts are exact.** Days the API leaves out inside a series are zeros (the API omits zero
  days). A topic with no article in a language has no series there.
- **Titles.** A series counts views of the article's title. A page renamed inside the span is
  joined across its old titles at the move dates, and an old title that now redirects to the
  page keeps adding its readers after the move (NewsAttention's method; [topics.md](topics.md)
  §3). Views through other redirects (other spellings) are not added to the main measure.
- **One call per series.** A per-article call returns the whole span, so the backfill costs one
  call per article and language (about 6,200 to 7,000 for the proposed set).

## 4. Daily views by country

- **Source:** Wikimedia's differentially private `country_project_page` files, used **as
  published**: the noise is never removed, missing rows are never treated as zeros and nothing
  is filled in.
- **Threshold.** A page appears for a country, project and day only when its noisy count is
  above the release threshold: **90 views** for lower-risk countries in the current set (from
  2023-02-06), 550 and 1,000 for medium and higher-risk countries (published from 2024-02-15),
  450 in the 2017–2023 set and 3,500 in the 2015–2017 set. This threshold is stated with every
  country figure. Rare cancers, small languages and small countries mostly fall below it.
- **Three methods.** The three sets differ in noise, thresholds and which views they count (the
  current set counts only the first 10 unique views of a device a day, on pages with more than
  150 views that day). A series that crosses 2017-02-09 or 2023-02-06 changes method there and
  must not be read as one continuous series. CancerPulse's first release uses the current set
  only; the historical sets are an option.
- **Known gaps:** United States rows from 2023-02-06 to 2023-09-19 and seven days in 2023 come
  from a smaller rebuild; the file for 2026-11-08 is empty.
- **Not comparable with the language counts.** Country figures count unique views per device,
  with noise; the language counts count all views. The two are never added or subtracted.
- Countries on the Country and Territory Protection List's "not published" class never appear.

## 5. The calendar

Events that may move attention, each with its date, its name as the source gives it and a link
to the primary page of the body that set or published it: US awareness months (presidential
proclamations in the Federal Register), USPSTF final recommendations on cancer screening, and
FDA's oncology approval notices. World Cancer Day (UICC) waits until its terms have been read.
No text of these pages is copied beyond names. Each event is linked to the topics it concerns.
Events are context for reading the series; their effect is not assumed.

## 6. Public figures' diagnoses (optional, not collected)

If the maintainer decides to include them: only diagnoses the person made public themselves,
stated in the person's own Wikipedia article with a citation, of people who were adults at the
time; only the person's Wikidata id, the cancer as stated, the date and the links. This follows
the stricter of Wikipedia's policy on living people and Wikidata's ("Values for living
individuals should generally not be supplied unless they can be considered widespread public
knowledge or are openly supplied by the individual themselves").

## 7. Updates

Daily rows, released weekly: a job fetches each new day after its data are complete (the
per-article API is loaded within hours; a country file is posted at about 02:30 UTC the next
day), checks it, and publishes a new version once a week. A day is fetched once; corrections are
announced.

## 8. Limits

- Page views reflect who reads Wikipedia and how they reach it. Changes in search engines, in
  answers shown before a click, in Wikipedia's apps and in Wikimedia's bot detection can move the
  counts without any change in interest; a reported rewrite of the 2026 dumps moved some views
  between the `user` and `automated` agents. Long-run trends need this caution.
- Languages are not countries. A language's counts mix readers from many places.
- Wikidata's codes and sitelinks contain errors; the topic set is reviewed by hand at each
  release, and its exclusion list is published.
- The calendar is US-centred at first (its public sources are US agencies) and incomplete.

## 9. An explorer (optional)

A small web page could show, for a chosen topic, its daily views in a few languages with the
calendar's events marked on the time axis, and, separately and labelled as noisy and
thresholded, the countries where the page passed the 90-view threshold that day. It would read
the released files only, link every event to its source, carry the "not medical advice"
notice, and not mimic Wikipedia's look. It is not needed for release 0.1.0.
