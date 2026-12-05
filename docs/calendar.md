# The calendar

**Draft for release 0.1.0 (not released).** Events that may move attention to cancer topics,
from 2015-07-01 to 2026-12-03: dates, names and links to the primary page of the body that set or
published them, never their text beyond names. The table is `data/calendar/events.csv` (613
events); its columns are in [schema.md](schema.md#calendar-dated-events). The calendar is
**US-centred**: its open primary sources are US agencies. Events are context for reading the
series; their effect on attention is not assumed.

## Sources

| Kind | Source | What is taken |
|---|---|---|
| US awareness months | Presidential proclamations with "Cancer" in the title, listed by the Federal Register's API; the month proclaimed read from the official text on GovInfo | title, signing date, the month, the GovInfo link |
| Screening and prevention recommendations | The USPSTF's pages: each cancer topic's final recommendation statement, and its earlier versions on the Task Force's archived pages | the topic's name, the statement's date, the link |
| Drug approvals | FDA's oncology approval notifications page, and for earlier years copies of FDA's own pages (see [sources.md](sources.md#10-the-calendars-pages-for-the-whole-span)) | the notice's name, its date, FDA's link; `read_from` names the copy |

Topics are linked by a rule: a topic is linked when its English title or label (or its plural)
appears in the event's name or, for an FDA notice, in its notice, after lower-casing and replacing
punctuation with spaces; general topics (cancer, neoplasm, carcinoma, metastasis) only when
nothing more specific is named. Rows are chosen by code with fixed rules from US federal pages,
with names and dates as the sources wrote them (`rule_selected`; no model wrote them).

## Counts by source and year

| Year | Awareness months | USPSTF | FDA approvals | All |
|---|---|---|---|---|
| 2015 (from July) | 4 | 0 | 22 | 26 |
| 2016 | 6 | 4 | 18 | 28 |
| 2017 | 2 | 1 | 39 | 42 |
| 2018 | 2 | 4 | 53 | 59 |
| 2019 | 3 | 3 | 39 | 45 |
| 2020 | 3 | 0 | 66 | 69 |
| 2021 | 6 | 2 | 58 | 66 |
| 2022 | 7 | 1 | 41 | 49 |
| 2023 | 7 | 1 | 45 | 53 |
| 2024 | 7 | 1 | 60 | 68 |
| 2025 | 1 | 0 | 54 | 55 |
| 2026 (to Dec 3) | 0 | 0 | 53 | 53 |
| **All** | **48** | **17** | **548** | **613** |

- **Awareness months:** National Breast Cancer Awareness Month 10, National Childhood Cancer
  Awareness Month 8, National Ovarian and National Prostate Cancer Awareness Months 6 each,
  National Colorectal Cancer Awareness Month 5, (National) Cancer Control Month 9, National Lung
  Cancer Awareness Month 3, National Cancer Prevention and Early Detection Month 1.
- **USPSTF:** breast (2016, 2024), colorectal (2016, 2021), skin cancer screening (2016, 2023),
  aspirin to prevent cardiovascular disease and colorectal cancer (2016), thyroid (2017),
  ovarian (2018), skin cancer counseling (2018), prostate (2018), cervical (2018), pancreatic
  (2019), BRCA-related cancer (2019), breast cancer medication to reduce risk (2019), lung (2021),
  vitamin and mineral supplements (2022).
- **FDA:** 212 notices from FDA's page read today (2023-01-19 on), 163 from the January 2023 copy
  of that page, 133 from FDA's Archive-It copy (to December 2020) and 40 from the January 2017
  copy that FDA's page links; 52 notices found on two pages were kept once.

## Gaps and limits

- **Presidents did not proclaim every month every year.** In 2017 to 2020 only Cancer Control
  Month, National Breast Cancer Awareness Month and, from 2019, National Childhood Cancer
  Awareness Month appear in the Federal Register; since 2025 only Cancer Control Month, 2025.
  Awareness months set by others (charities, agencies) are not recorded.
- **USPSTF:** final statements only (drafts, evidence reviews and topics in progress are not
  events); recommendations from before July 2015 that still stand (bladder 2011, testicular
  2011, oral 2013) are outside the span.
- **FDA:** "FDA does not issue approval announcements for every approval or drug label update
  that occurs in oncology and hematology." The former page also listed approvals for blood
  disorders that are not cancers; they are kept as FDA listed them, and 81 FDA events name no
  topic of the set. Named drugs are not topics in 0.1.0.
- **World Cancer Day (4 February)** is not recorded: no US federal page found names it with its
  date (the Federal Register's API has no document mentioning it), and its organiser's site
  refused this project's client.
- **No public figures** are recorded.
