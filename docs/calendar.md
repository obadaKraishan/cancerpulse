# The calendar (draft)

**Draft, 2026-12-04.** Events that may move attention to cancer topics: dates, names and links
to the primary page of the body that set or published them, never their text beyond names.
The sample is in `data/calendar/sample.csv`; the table's columns are in
[schema.md](schema.md#5-calendar-events-that-may-move-attention).

## Sources

| Kind | Source (primary) | What is taken | Coverage found |
|---|---|---|---|
| US awareness months | Presidential proclamations: the Federal Register's API for the list, the official text on GovInfo for the month proclaimed | title, signing date, month, link | Cancer Control Month (April), National Colorectal Cancer Awareness Month (March), National Cancer Prevention and Early Detection Month (April), National Prostate, Ovarian and Childhood Cancer Awareness Months (September), National Breast Cancer Awareness Month (October), National Lung Cancer Awareness Month (November): between 2018 and 2024 among the 100 newest of the 251 documents that match "cancer" (older ones not read); since 2025 only "Cancer Control Month, 2025" |
| Screening recommendations | USPSTF recommendation pages | topic name, date of the final recommendation statement, link | breast (2024-04-30), colorectal (2021-05-18), lung (2021-03-09), cervical (2018-08-21, being updated), prostate (2018-05-08), skin (2023-04-18); earlier versions are on the pages' archives (not read yet) |
| Drug approvals | FDA's Oncology (Cancer)/Hematologic Malignancies Approval Notifications | notice title, date, link | 212 notices on the page, 2023-01-19 to 2026-12-03; earlier years are on archive pages (not read yet); "FDA does not issue approval announcements for every approval" |
| World Cancer Day | UICC's worldcancerday.org | the day and the year's name | **not read**: the site answered HTTP 406 to this project's client; waits for the maintainer |
| HHS National Health Observances | ODPHP's monthly features | | a cross-check only: cancer appears in its 2023 features (colorectal in March, breast in October) and not in 2024 to 2026 |
| NCI | cancer.gov | | no current list of awareness months found |

Each event is linked to the topics it concerns (`topics`, Wikidata ids). Events carry the
country they belong to (`US` for all of these) and are context: their effect on attention is
not assumed.

## The sample: 20 events

| Date | Kind | Name (link to the source) | Source date | Topics |
|---|---|---|---|---|
| 2018-05-08 | Screening recommendation | [Prostate Cancer: Screening](https://www.uspreventiveservicestaskforce.org/uspstf/recommendation/prostate-cancer-screening) | 2018-05-08 | Q181257, Q7250979, Q409450 |
| 2018-08-21 | Screening recommendation | [Cervical Cancer: Screening](https://www.uspreventiveservicestaskforce.org/uspstf/recommendation/cervical-cancer-screening) | 2018-08-21 | Q160105, Q5065348, Q942976 |
| 2021-03-09 | Screening recommendation | [Lung Cancer: Screening](https://www.uspreventiveservicestaskforce.org/uspstf/recommendation/lung-cancer-screening) | 2021-03-09 | Q47912, Q6704277 |
| 2021-05-18 | Screening recommendation | [Colorectal Cancer: Screening](https://www.uspreventiveservicestaskforce.org/uspstf/recommendation/colorectal-cancer-screening) | 2021-05-18 | Q188874, Q840387 |
| 2023-04-18 | Screening recommendation | [Skin Cancer: Screening](https://www.uspreventiveservicestaskforce.org/uspstf/recommendation/skin-cancer-screening) | 2023-04-18 | Q192102, Q180614 |
| 2024-03-01 to 2024-03-31 | Awareness month | [National Colorectal Cancer Awareness Month, 2024](https://www.govinfo.gov/content/pkg/FR-2024-03-05/html/2024-04818.htm) | 2024-02-29 | Q188874 |
| 2024-04-01 to 2024-04-30 | Awareness month | [National Cancer Prevention and Early Detection Month, 2024](https://www.govinfo.gov/content/pkg/FR-2024-04-03/html/2024-07188.htm) | 2024-03-29 | Q12078, Q3044843 |
| 2024-04-30 | Screening recommendation | [Breast Cancer: Screening](https://www.uspreventiveservicestaskforce.org/uspstf/recommendation/breast-cancer-screening) | 2024-04-30 | Q128581, Q17011492, Q324634 |
| 2024-09-01 to 2024-09-30 | Awareness month | [National Childhood Cancer Awareness Month, 2024](https://www.govinfo.gov/content/pkg/FR-2024-09-05/html/2024-20121.htm) | 2024-08-30 | Q5097977 |
| 2024-09-01 to 2024-09-30 | Awareness month | [National Ovarian Cancer Awareness Month, 2024](https://www.govinfo.gov/content/pkg/FR-2024-09-05/html/2024-20122.htm) | 2024-08-30 | Q172341 |
| 2024-09-01 to 2024-09-30 | Awareness month | [National Prostate Cancer Awareness Month, 2024](https://www.govinfo.gov/content/pkg/FR-2024-09-05/html/2024-20124.htm) | 2024-08-30 | Q181257 |
| 2024-10-01 to 2024-10-31 | Awareness month | [National Breast Cancer Awareness Month, 2024](https://www.govinfo.gov/content/pkg/FR-2024-10-03/html/2024-22986.htm) | 2024-09-30 | Q128581 |
| 2024-11-01 to 2024-11-30 | Awareness month | [National Lung Cancer Awareness Month, 2024](https://www.govinfo.gov/content/pkg/FR-2024-11-05/html/2024-25807.htm) | 2024-10-31 | Q47912 |
| 2025-04-01 to 2025-04-30 | Awareness month | [Cancer Control Month, 2025](https://www.govinfo.gov/content/pkg/FR-2025-04-09/html/2025-06158.htm) | 2025-04-03 | Q12078 |
| 2026-10-19 | Approval | [FDA grants accelerated approval to dostarlimab for locally advanced rectal cancer](https://www.fda.gov/drugs/cancer-approvals/fda-grants-accelerated-approval-dostarlimab-locally-advanced-rectal-cancer) | 2026-10-19 | Q2739660 |
| 2026-10-22 | Approval | [FDA grants traditional approval for pembrolizumab or pembrolizumab and berahyaluronidase alfa-pmph for unresectable or metastatic TMB-H solid tumors with updated indication](https://www.fda.gov/drugs/cancer-approvals/fda-grants-traditional-approval-pembrolizumab-or-pembrolizumab-and-berahyaluronidase-alfa-pmph) | 2026-10-22 | Q13896859, Q12078 |
| 2026-11-13 | Approval | [FDA approves durvalumab with enfortumab vedotin-ejfv for muscle invasive bladder cancer](https://www.fda.gov/drugs/cancer-approvals/fda-approves-durvalumab-enfortumab-vedotin-ejfv-muscle-invasive-bladder-cancer) | 2026-11-13 | Q504775, Q19904005 |
| 2026-11-17 | Approval | [FDA grants accelerated approval to neladalkib for previously treated locally advanced or metastatic ALK-positive non-small cell lung cancer](https://www.fda.gov/drugs/cancer-approvals/fda-grants-accelerated-approval-neladalkib-previously-treated-locally-advanced-or-metastatic-alk) | 2026-11-17 | Q3658562, Q47912 |
| 2026-11-23 | Approval | [FDA approves giredestrant for adjuvant treatment of ER-positive, HER2-negative, Stage I, II, and III breast cancer at intermediate to high risk of recurrence](https://www.fda.gov/drugs/cancer-approvals/fda-approves-giredestrant-adjuvant-treatment-er-positive-her2-negative-stage-i-ii-and-iii-breast) | 2026-11-23 | Q128581 |
| 2026-11-24 | Approval | [FDA approves bezuclastinib in combination with sunitinib for advanced gastrointestinal stromal tumors](https://www.fda.gov/drugs/cancer-approvals/fda-approves-bezuclastinib-combination-sunitinib-advanced-gastrointestinal-stromal-tumors) | 2026-11-24 | Q1495661 |

The selection and the topic links were drafted by a language model (`provenance:
llm_generated_unreviewed`); the dates, names and links are read by code from the saved pages.

## Public figures' diagnoses (an option; schema only)

The model `PublicFigureDiagnosis` (in `src/cancerpulse/models.py`) and
[schema.md](schema.md#6-public_figures-optional-schema-only-nothing-collected) define the table.
The rules, the stricter of Wikipedia's policy on living people and Wikidata's ([sources.md](sources.md#6-people-the-rules-for-an-optional-table-of-public-figures-diagnoses)):

- only a diagnosis the person made public themselves, stated in the person's own Wikipedia
  article with a citation; the article is linked at the revision read, with the source it cites;
- only the person's Wikidata id, the cancer as stated, the date it was made public and the links;
  nothing else about their health;
- no one who was a minor when it was made public;
- the model refuses a row that breaks these rules.

No person has been collected. Whether the table exists at all is the maintainer's decision.
