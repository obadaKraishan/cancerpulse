# Sources and their terms

Every quote below was read on **2026-12-04** on the primary page linked next to it, with this
project's client (each request is in `data/usage_log.csv`). Quotes are exact; "…" marks a cut.

## 1. Wikimedia Analytics API (page views by article)

Pages: [access policy](https://doc.wikimedia.org/generated-data-platform/aqs/analytics-api/documentation/access-policy.html),
[rate limits](https://www.mediawiki.org/wiki/Wikimedia_APIs/Rate_limits),
[page views](https://doc.wikimedia.org/generated-data-platform/aqs/analytics-api/concepts/page-views.html),
[troubleshooting](https://doc.wikimedia.org/generated-data-platform/aqs/analytics-api/documentation/troubleshooting.html).

- **License.** "Data provided by the API is available under the CC0 1.0 license". "By using the
  API, you agree to Wikimedia's terms of use and privacy policy."
- **User-Agent.** "The API requires an HTTP User-Agent header for all requests." "Clients making
  requests without a User-Agent header may be blocked without notice." Preferred format:
  "`<client name>/<version> (<contact information>) <library/framework name>/<version>`".
  CancerPulse sends `cancerpulse/<version> (https://github.com/obadaKraishan)
  python-requests/<version>`: a URL, never an email address.
- **Rate limits.** "The rate limits described on this page are new in 2026 and are subject to
  experimentation and change." Unauthenticated "bot requests with a compliant User-Agent header"
  get **200** requests a minute; limits "are enforced per-minute". Clients should "limit the
  number of concurrent requests to 3 or fewer" and "respect the Retry-After header provided with
  a 429 Too Many Requests status code". "If no such header is present, clients should wait at
  least five seconds, or implement exponential back-off."
  **CancerPulse:** one request at a time, at least 1.05 s apart (at most about 57 a minute,
  under the 60 a minute this project allows itself while another project may be calling
  Wikimedia); back-off starts at 5 s when no Retry-After is sent.
- **Redirects.** "Redirects, particularly redirects based on alternate spellings of a page
  title, aren't counted as views of the actual page."
- **Agents.** "Page views associated with user agents that self-identify as bots receive the
  spider category. Other automated traffic, identified as such based on a set of heuristics,
  receives the automated category instead." CancerPulse asks for the `user` agent.
- **Zeros and gaps.** "404 not found responses from the API can mean that there are 0 page views
  for the given project, time span and filters specified in the query. This error may also occur
  if your client requests data that hasn't been loaded into the API's database". "zero values are
  omitted from API responses". Loading "is usually done within a few hours, but can take 24
  hours or more if there are problems."

## 2. Page-view dumps

Pages: [Pageview complete README](https://dumps.wikimedia.org/other/pageview_complete/readme.html),
[dumps license page](https://dumps.wikimedia.org/legal.html).

- "Pageview complete is our best effort to provide a comprehensive timeseries of per-article
  pageview data for Wikimedia projects. Data spans from December 2007 to the present". It has
  "Page IDs (from 2015 onwards)" and, "From 2020 on, … numbers on agents detected through our bot
  detection filters".
- **License.** "All Analytics datasets are available under the Creative Commons Zero (CC0)
  public domain dedication, unless otherwise specified."
- **Size.** A daily `user` file is about 0.5 to 0.8 GB (bzip2) and a monthly one about 5.7 GB
  (NewsAttention's reading of November 2026). For a topic set of a few thousand articles the
  per-article API is far cheaper than the dumps, so the dumps are not used in the backfill
  unless the API cannot serve it.
- **A rewrite of recent dumps.** A third-party dataset card on Hugging Face
  (`lgelauff/wikipedia-pageviews-folded-15wikis-2024-2026`) reports that Wikimedia rewrote the
  dumps from 2026-06-20 on in November 2026, moving some views between the `user` and `automated`
  agents (user views 0.7 to 2.0% lower on the days it checked). Not yet confirmed on a Wikimedia
  page; whether the API's counts changed too is an open question for the backfill.

## 3. Differentially private page views by country, project and page

Pages: [current README](https://analytics.wikimedia.org/published/datasets/country_project_page/00_README.html),
[current files](https://analytics.wikimedia.org/published/datasets/country_project_page/),
[historical README](https://analytics.wikimedia.org/published/datasets/country_project_page_historical/00_README.html),
[pre-2017 README](https://analytics.wikimedia.org/published/datasets/country_project_page_historical_pre_2017/00_README.html),
[Phabricator T267283](https://phabricator.wikimedia.org/T267283),
[dumps license page](https://dumps.wikimedia.org/legal.html).

- **License.** The READMEs name no license. The dumps license page covers them: "All Analytics
  datasets are available under the Creative Commons Zero (CC0) public domain dedication, unless
  otherwise specified." This is the license CancerPulse relies on for the country table.
- **Threshold.** The current README: "Threshold the data so that only rows with >90 pageviews
  (for lower risk countries — >550 pageviews and >1000 pageviews for medium and higher risk
  countries, respectively) are released." T267283: "We have a minimum release threshold of: 90
  pageviews per country-project-page (from 6 Feb 2023 to present) 450 pageviews per
  country-project-page (from 9 Feb 2017 to 5 Feb 2023) 3500 pageviews per country-project-page
  (from 1 July 2015 to 8 Feb 2017)".
- **Which views.** "the first 10 unique pageviews for a given device in a given day", from pages
  that "have received >150 global pageviews on that day". Noise: "Gaussian zCDP", "Sensitivity:
  10 unique pageviews". "For lower risk countries, pageview counts are 95% likely to be within
  35.7 pageviews of the true value." "Values that are closer to the release threshold of 90 (or
  550, or 1000) are likelier to be spurious." "the title in the dataset might not be the
  canonical non-redirect name". "From 25 May 2023 on, a more aggressive filter was used to only
  retrieve human-contributed views, not bot/web indexer views."
- **Countries.** "country (excluding countries with a "not published" risk classification on
  the Country and Territory Protection List)".
- **Dates covered.** Current set: "Time range: 6 Feb 2023 - present"; "Time granularity:
  daily". Historical: "Time range: 9 Feb 2017 - 5 Feb 2023" (count column `private_count`).
  Pre-2017: "Time range: 1 July 2015 - 8 Feb 2017" (no Wikidata id column). Known gaps: "data
  from the United States was not published from 6 Feb 2023 to 19 Sep 2023", and "seven days of
  data (19 Jun 2023; 25 Oct 2023; and 13, 17, 19, 23, and 27 Nov 2023) were previously missing",
  later rebuilt as "smaller datasets".
- **How often.** One file a day, posted the next day: the file for 2026-12-03 was posted at
  02:30 UTC on 2026-12-04 (the listing's time).
- **File sizes (the listing, read 2026-12-04).** 1,397 files, `2023-02-06.tsv` to
  `2026-12-03.tsv`, no day without a file, about **32.5 GB** in all. Yearly medians: 22 MB (2023),
  24 MB (2024), 22 MB (2025), 19 MB (2026); the latest days are 15 to 18 MB. The file for
  2026-11-08 is empty (0 bytes). Files are served gzip-compressed and read as tab-separated text
  without a header (seven columns: country name, country code, project, page id, page title,
  Wikidata id, count), as NewsAttention found.
- **CancerPulse uses the counts as published:** missing rows are never zeros, the noise is never
  removed, nothing is filled in, and the 90-view threshold (550 and 1,000 for medium and higher
  risk countries) is stated wherever country figures appear.

## 4. Wikidata

Pages: [Wikidata:Licensing](https://www.wikidata.org/wiki/Wikidata:Licensing),
[Wikidata Query Service user manual](https://www.mediawiki.org/wiki/Wikidata_Query_Service/User_Manual),
[maxlag](https://www.mediawiki.org/wiki/Manual:Maxlag_parameter),
[Wikidata:Data access](https://www.wikidata.org/wiki/Wikidata:Data_access).

- **License.** "All structured data (i.e. the main, Property, Lexeme, and EntitySchema
  namespaces) is released into the public domain under Creative Commons Zero."
- **Query service rules.** "There is a hard query deadline configured which is set to '''60
  seconds'''." "One client (user agent + IP) is allowed 60 seconds of processing time each 60
  seconds"; "One client is allowed 30 error queries per minute"; "Clients exceeding the limits
  above are throttled with HTTP code 429." "If the client ignores 429 responses and continues to
  produce requests over the limits, it can be temporarily banned from the service." "Clients who
  don't comply with the User-Agent policy may be blocked completely". "access to the service is
  limited to 5 parallel queries per IP." The manual now opens with: "v2 of the Wikidata Query
  Service is now available. This page describes the v1 service."
- **maxlag.** CancerPulse sends `maxlag=5` to every Action API call and waits as told. On
  2026-12-04 at 18:02 UTC Wikidata's Action API reported **51.2 s** of lag, so a call stopped
  after five waits (the same condition NewsAttention met on 2026-11-13).

## 5. Calendar sources

| Source | What it gives | Terms (quoted) | How CancerPulse uses it |
|---|---|---|---|
| **Federal Register**, presidential proclamations ([API](https://www.federalregister.gov/api/v1/documents.json)) | US awareness months set by proclamation: for example "National Breast Cancer Awareness Month, 2024" (signed 2024-09-30), "National Colorectal Cancer Awareness Month, 2024", "National Lung Cancer Awareness Month, 2024", "Cancer Control Month, 2025" | US government work. The site's HTML pages turn scripts away: "programmatic access to these sites is limited to access to our extensive developer APIs"; the API answered. | Month, proclamation title, signing and publication dates, document number, link |
| **HHS, ODPHP National Health Observances** ([archive](https://odphp.health.gov/national-health-observances/archive)) | Monthly features of "select National Health Observances"; cancer appears only in 2023 (March: colorectal cancer; October: breast cancer). The 2024 to 2026 features read name no cancer observance. | "The information presented on odphp.health.gov … is in the public domain. This means it may be freely distributed and copied — but please include a link to our website and acknowledge ODPHP as the source." ([copyright policy](https://odphp.health.gov/copyright-policy)) | A secondary cross-check only; it is not a full list |
| **NCI** | No current list of cancer awareness months was found on cancer.gov; NCI's "Cancer-Related Health Observances Calendar" survives only in web archives of 2008 and 2009 | "Unless otherwise indicated, all text within National Cancer Institute (NCI) products is free of copyright and may be reused without our permission. Credit the National Cancer Institute as the source." ([reuse policy](https://www.cancer.gov/policies/copyright-reuse)) | Not a calendar source for now |
| **USPSTF** recommendation pages | Final recommendation statements with their dates, for example breast cancer screening (April 30, 2024), colorectal (May 18, 2021), lung (March 09, 2021), cervical (August 21, 2018; "This topic is being updated"), prostate (May 08, 2018), skin (April 18, 2023) | AHRQ "permits members of the public to reproduce, redistribute, publicly display, and incorporate USPSTF work into other materials provided that it is reproduced without any changes"; "This work may not be reproduced, reprinted, or redistributed for a fee, nor may the work be sold for profit or incorporated into a profit-making venture without the express written permission of AHRQ." "Recommendations made by the USPSTF are independent of the U.S. government." ([copyright notice](https://www.uspreventiveservicestaskforce.org/uspstf/recommendation-topics/copyright-notice)) | Topic name, status (final or draft), date and link only; no recommendation text or grade |
| **FDA**, [Oncology (Cancer)/Hematologic Malignancies Approval Notifications](https://www.fda.gov/drugs/resources-information-approved-drugs/oncology-cancer-hematologic-malignancies-approval-notifications) | 212 notices on the page when read, newest 12/3/2026; "FDA does not issue approval announcements for every approval or drug label update that occurs in oncology and hematology." | "Unless otherwise noted, the contents of the FDA website (www.fda.gov) — both text and graphics — are not copyrighted. They are in the public domain and may be republished, reprinted and otherwise used freely by anyone without the need to obtain permission from FDA." ([website policies](https://www.fda.gov/about-fda/about-website/website-policies)) | Date, drug name, indication in a few words, link |
| **World Cancer Day** (UICC) | The day and its yearly theme (not read: see below) | worldcancerday.org and uicc.org answered **HTTP 406** to this client, also when asked for `text/html`; their terms were not read | Waits for the maintainer to read the terms in a browser |

## 6. People: the rules for an optional table of public figures' diagnoses

Pages: [Wikipedia:Biographies of living persons](https://en.wikipedia.org/wiki/Wikipedia:Biographies_of_living_persons),
[Wikidata:Living people](https://www.wikidata.org/wiki/Wikidata:Living_people),
[Wikidata properties that may violate privacy](https://www.wikidata.org/wiki/Wikidata:WikiProject_Properties/Wikidata_properties_that_may_violate_privacy).

- Wikipedia: "Biographies of living persons ("BLPs") must be written conservatively and with
  regard for the subject's privacy." For public figures, "BLPs should simply document what these
  sources say" and, without "multiple reliable third-party sources", "leave it out". "The
  standard for inclusion of personal information of living persons is higher than mere existence
  of a reliable source that could be verified." The policy has no rule written for medical
  conditions; its rule for sensitive categories (beliefs, sexual orientation) asks that "the
  subject has publicly self-identified".
- Wikidata: "we strive to provide only information in whose veracity we have a high confidence
  and which doesn't violate a person's reasonable expectations of privacy." "Values for living
  individuals should generally not be supplied unless they can be considered widespread public
  knowledge or are openly supplied by the individual themselves". "medical condition" (P1050) is
  on the list of properties that may violate privacy.
- **The stricter rule, which CancerPulse would follow:** a diagnosis enters only if the person
  made it public themselves **and** their own Wikipedia article states it with a citation. The
  table records the person's Wikidata id, the cancer as stated, the date it was made public and
  the article link (with its revision and the cited source), nothing else about their health,
  and no minors. Draft schema in [calendar.md](calendar.md); no person has been collected.

## 7. Wikimedia's trademarks

Page: [Wikimedia Foundation Trademark Policy](https://foundation.wikimedia.org/wiki/Policy:Wikimedia_Foundation_Trademark_Policy).

- Nominative use: "You can use the non-stylized wordmarks (e.g., "Wikipedia") to describe: …
  A derivative work of Wikimedia content in a way that is not misleading (e.g., "the
  encyclopedic content on this site is derived from Wikipedia")."
- "please make sure that your use does not suggest endorsement by or affiliation with the
  Wikimedia Foundation."
- CancerPulse uses the plain word "Wikipedia" to describe where the counts come from, uses no
  Wikimedia logo, and states that it is not endorsed by or affiliated with the Wikimedia
  Foundation.

## 8. Pages for the maintainer to read by hand

- [worldcancerday.org terms and conditions](https://www.worldcancerday.org/terms-and-conditions),
  its [FAQ](https://www.worldcancerday.org/about/faqs) and
  [UICC's terms](https://www.uicc.org/terms-and-conditions): HTTP 406 to scripts.
- The Federal Register's [API documentation](https://www.federalregister.gov/developers/documentation/api/v1):
  scripts are shown a CAPTCHA page; the API itself answers.

## 9. Wikimedia's change in bot detection (2026)

Read on 2026-12-04 with this project's client:
[KAPOW (bot detection system)](https://wikitech.wikimedia.org/wiki/KAPOW_(bot_detection_system))
on wikitech, its status task [T442233](https://phabricator.wikimedia.org/T442233), and the
Wikimedia Foundation's post
[The New Era of Wikimedia Traffic](https://diff.wikimedia.org/2026/11/19/the-new-era-of-wikimedia-traffic-thinking-beyond-pageviews/)
(Diff, 2026-11-19).

- **What changed.** "KAPOW … is a bot detection system in the Data Platform. This system
  classifies traffic data to distinguish automated and human traffic, impacting our pageviews
  data." The Diff post: "We made large improvements to bot detection in March 2025 and again in
  late June 2026, including the introduction of KAPOW … These improvements have lowered reported
  human pageview counts by reclassifying traffic previously identified as human as automated
  traffic."
- **When, and how far back.** Deployed 2026-10-26; then a backfill that "will retroactively apply
  the KAPOW classification to private and public daily datasets, from June 20th to October 26th
  … Since some of these datasets are public, changes will show on Superset, AQS, Wikistats,
  Pageviews tool, etc." End of backfill 2026-11-23: "All affected datasets are showing
  KAPOW-classified data. Hourly and daily datasets: since June 20th".
- **The per-article API changed too.** AQS is the Analytics API. T442233 ("KAPOW initial
  backfill", closed as resolved) lists `cassandra_load_pageview_per_article_daily` and
  `cassandra_load_pageview_per_project_daily` as done for June to October. The daily
  differentially private country files are not on its list.
- **Details are private.** "we consider the details of KAPOW to be private, including its code,
  detailed documentation and output data."

## 10. The calendar's pages for the whole span

- **Federal Register API** (one query: presidential proclamations matching "cancer", published
  from 2015-06-01; 108 documents, 49 with "Cancer" in the title) and **GovInfo** for each
  proclamation's official text (the month proclaimed). The API's search for "World Cancer Day"
  in every document type returned **no document**.
- **USPSTF:** the site's search for "cancer" (20 topics); each cancer topic's page (date of the
  final recommendation statement, and links to earlier versions as
  `/uspstf/recommendation/<topic>-<month>-<year>`); the earlier versions inside the span read
  on those archived pages (breast January 2016, colorectal June 2016, skin July 2016, aspirin
  and cancer April 2016).
- **FDA:** the current notification page (2023-01-19 on). For earlier years FDA's page links
  "2017-2022" to its own [Archive-It collection](https://wayback.archive-it.org/7993/20201219232235/https://www.fda.gov/drugs/resources-information-approved-drugs/hematologyoncology-cancer-approvals-safety-notifications)
  (captured 2020-12-19; FDA's collection has no later capture of that page) and "2006-2016" to a
  [Wayback Machine capture](https://web.archive.org/web/20170111064250/http://www.fda.gov/Drugs/InformationOnDrugs/ApprovedDrugs/ucm279174.htm).
  The years in between were read from a Wayback Machine capture of the current page taken on
  2023-01-21, whose table runs from 2020-01-08 to 2023-01-19. Events read from a copy name it in
  `read_from`; `source_url` is FDA's own address for the notice.
