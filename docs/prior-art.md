# Prior art

The question: does a **maintained** (still updated), **multilingual**, **public** dataset of
Wikipedia attention to cancer topics already exist? The sweep was run on **2026-12-04** and
bounded to about an hour. Every registry search that this machine sent is in
`data/usage_log.csv`; web and literature searches made through search services are listed here
with their queries.

## How the sweep was run

| Where | Queries | Hits looked at |
|---|---|---|
| Hugging Face datasets | "wikipedia pageviews", "pageviews", "cancer wikipedia", "wikipedia page views health" | 13 distinct datasets; 0 for the two cancer and health queries |
| Zenodo (records API, 25 a page) | `wikipedia AND cancer AND (pageviews OR "page views")`; the same with `health OR medical OR disease`; `"wikipedia pageviews" OR "wikipedia page views"` | 2, 19 and 52 records (first 25 of each read) |
| Kaggle (CLI search) | "wikipedia cancer", "wikipedia pageviews", "wikipedia page views health", "cancer awareness", "pageviews disease" | 9, 20, 6, 20 and 0 datasets (titles read) |
| GitHub (repository search) | six cancer and health phrases (no results), then "wikipedia pageviews" and "wikipedia page views" (100 and 93 repositories, filtered for health words) | 4 health-related repositories |
| Harvard Dataverse (search API) | "wikipedia pageviews", "wikipedia cancer", `"page views" wikipedia health` | 264, 2,542 and 46,968 datasets (first 50 titles of each read) |
| OSF (SHARE search) | "wikipedia pageviews cancer", "wikipedia pageviews" | 0 and 10 |
| Europe PMC (covers PubMed) | `(wikipedia AND (pageviews OR "page views" OR "page view")) AND (cancer OR tumor OR tumour OR oncology)`; the same with `health OR disease OR medical`; the papers citing Mondia et al. (2022), Kamiński et al. (2023) and Alibudbud (2023) | 96 and 276 records; 10, 7 and 3 citing papers |
| Consensus (papers) | "Wikipedia page views cancer awareness months public attention time series" | 20 papers |
| Web search | cancer page-view datasets; awareness-month studies; celebrity diagnoses; screening guideline changes; WikiProject Medicine lists; medical page-view dashboards | about 60 results |
| Wikimedia's own pages | WikiProject Medicine's Popular pages, Stats and Topviews2018byLang; User:West.andrew.g/Popular medical pages; Meta's Wiki Project Med/traffic | 5 pages read |

## Datasets and lists

"Cannot" names what a researcher could not do with the resource if they wanted daily attention
to cancers, screening tests and treatments, by language and country, next to dated events.

| Resource | What it holds | Size | License | Living or frozen | What a researcher cannot do with it |
|---|---|---|---|---|---|
| Arroyo-Machado, Rafols and Díaz-Faes (2026), *Data for "Bringing public attention to disease into global health priority-setting"*, Zenodo [10.5281/zenodo.21694438](https://doi.org/10.5281/zenodo.21694438), with the preprint [10.5281/zenodo.21741420](https://doi.org/10.5281/zenodo.21741420) | Monthly human page views "across all language editions" of the primary Wikipedia article of 236 diseases in the Global Burden of Disease 2023 classification (neoplasms among them), 2016 to 2023, beside DALYs and OpenAlex publication counts; a manual cause-to-article mapping | Raw data 33.2 MB, mapping 54 KB, aggregates 58 KB | CC BY 4.0 | Frozen (one deposit; 2016 to 2023) | Daily series; anything after 2023; screening tests, treatments or cancers outside the GBD causes; country figures; a calendar of events. It is the closest resource found, and it is built for a different question (burden against attention against research). |
| Arroyo-Machado, Costas and Díaz-Faes (2024), STI 2024 research-in-progress paper, Zenodo [10.5281/zenodo.13750663](https://doi.org/10.5281/zenodo.13750663) | A preprint on page views of health conditions against OpenAlex research effort | 1.8 MB PDF | CC BY 4.0 | Frozen | No data files in the record. |
| [EPI-Eval/wikipedia-pageviews](https://huggingface.co/datasets/EPI-Eval/wikipedia-pageviews) (Hugging Face) | Daily English Wikipedia views (all agents) of 12 hand-picked infectious-disease articles (influenza, COVID-19, measles and others), 2015-07-01 to 2026-04-25 | 43,056 rows | CC BY-SA 4.0 | Last ingested 2026-04-26 | Cancer; any language but English; human views only. |
| [vtasca/wikipedia-pageviews](https://huggingface.co/datasets/vtasca/wikipedia-pageviews) (also on Kaggle and GitHub) | The 100 most viewed English articles each day since 2016 | 4.3 MB on Kaggle | "cc" (version not stated) | Living (updated 2026-12-03) | Follow a topic: a cancer article appears only on days it is in the top 100. |
| [lgelauff/wikipedia-pageviews-folded-15wikis-2024-2026](https://huggingface.co/datasets/lgelauff/wikipedia-pageviews-folded-15wikis-2024-2026) (Hugging Face) | Daily views from the `pageview_complete` dumps, redirects folded onto their targets, for a fixed set of 4.1 million titles plus a 1% sample, in 15 language editions, 2024-08-01 to 2026-09-25, kept as the dumps stood before Wikimedia rewrote them from 2026-06-20 on | 1 to 10 billion rows, 4,718 files | CC0 | Frozen by design (a "vintage") | Any day before August 2024 or after September 2026; a defined cancer topic set; countries. |
| [Rosmaryn/wikipedia-pageviews-esoteric-topics-2016-2026](https://huggingface.co/datasets/Rosmaryn/wikipedia-pageviews-esoteric-topics-2016-2026) (Hugging Face) | Monthly human views of 33 esoteric topics (Wikidata items) in 6 languages, 2016 to 2026 | 23,339 rows | CC BY 4.0 | One release | Cancer. It shows the item-by-language design CancerPulse also uses. |
| Other Hugging Face page-view sets: [wikimedia-community/english-wikipedia-pageviews-by-second](https://huggingface.co/datasets/wikimedia-community/english-wikipedia-pageviews-by-second), Cyro1 `enwiki_pageviews_*_m` (monthly English, 2020 to 2023), Mikimi `ru-wikipedia-daily-pageviews-full-text`, `itsalissonsilva/wikimedia-pageviews-forecasting`, EPI-Eval forecasts | General or forecasting page-view data | various | various | mixed | None is about cancer or health topics. |
| Kaggle page-view sets (for example `danielaijdkx/indonesian-wikipedia-daily-top-articles`, `johnnykhan1/wikipedia-pageviews-celebrities-games`, `sertanafak/music-artists-11-years-of-daily-wikipedia-views`) | Living daily or monthly views for other topics | small | various | Some living | Cancer. Kaggle's cancer-awareness sets ("October - Breast Cancer Awareness Month", "Breast Cancer Stat & Aware Dataset (2000-2026)", cancer news sets) show no Wikipedia views in their titles and descriptions (not opened). |
| GitHub: `wcwagner/wikidemics` (2017), `mattiapdo/predict_flu_through_wikipedia` (2018), `tliu-2/data-512-homework_1` (2024 course homework), `KautiManyam/Dengue-Fever-Nowcasting-for-India` (2026) | Code that fetches page views for epidemic forecasting or coursework | code | various | Frozen | Cancer; a published dataset. |
| Harvard Dataverse | No dataset of Wikipedia views of cancer or health topics among the titles read; nearest: "Wikipedia Vitality Panel (WVP), 2016–2025" (language vitality) and "Attention-Stimulated Reporting in the FDA Adverse Event Reporting System" (2026; not opened) | | | | |
| OSF | No cancer hit; 10 general page-view projects and registrations | | | | |
| WikiLingDiv (2026), Zenodo [10.5281/zenodo.22127016](https://doi.org/10.5281/zenodo.22127016) | Yearly page views of 340 language editions by 239 countries, 2015 to 2024 | | CC BY 4.0 | Frozen | Topics: it counts whole language editions, not articles. |
| Wiki4Cancers ([dataset page](https://perso.utinam.cnrs.fr/~lages/datasets/Wiki4Cancers/); Rollin, Lages and Shepelyansky, PLOS ONE 2019, [10.1371/journal.pone.0222508](https://doi.org/10.1371/journal.pone.0222508)) | A link network of 37 cancer types, 203 cancer drugs and 195 countries in Wikipedia (the page's summary names English Wikipedia as of May 2017) | | not checked | Frozen (2017 snapshot) | Attention over time: it holds links, not views. |
| [WikiProject Medicine/Popular pages](https://en.wikipedia.org/wiki/Wikipedia:WikiProject_Medicine/Popular_pages) (WP:MED1000) | The 1,000 most viewed English pages in WikiProject Medicine's scope for one month (November 2026 when read), views of redirects included; made by Wiki Project Med Foundation since July 2026 | 1,000 rows a month | page text CC BY-SA | Living, but each month overwrites the last (history only in page revisions) | Other languages; pages below the top 1,000; daily data; a cancer subset; a download. |
| [User:West.andrew.g/Popular medical pages](https://en.wikipedia.org/wiki/User:West.andrew.g/Popular_medical_pages) | The about 5,000 most viewed English medical articles over the past 7 days, updated each Sunday | about 5,000 rows a week | page text CC BY-SA | Living, overwritten weekly | The same limits as WP:MED1000, weekly. |
| [WikiProject Medicine/Topviews2018byLang](https://en.wikipedia.org/wiki/Wikipedia:WikiProject_Medicine/Topviews2018byLang) and [WikiProject Medicine/Stats](https://en.wikipedia.org/wiki/Wikipedia:WikiProject_Medicine/Stats) | Yearly 2018 top medical pages in each language; 2013 to 2019 statistics | | page text CC BY-SA | Frozen | Anything after 2018; daily data. |
| Wikimedia's Pageviews Analysis tools (Pageviews, Langviews, Massviews) | Interactive charts and CSV exports for chosen pages | | page views CC0 | Tools, always current | A curated topic set, a stable release, country figures or a calendar: each user builds their own query. |

## Studies

**Cancer and Wikipedia page views (one-off event studies).**
- Mondia, Espiritu and Jamora (2022), *Front Oncol* 12:855534: Google Trends for brain tumour
  terms (January 2004 to January 2021) and Wikipedia views (July 2007 to January 2021) from the
  Pageviews tool; peaks matched to news. Cited 10 times (Europe PMC); none of the citing papers
  builds a maintained Wikipedia cancer dataset (their topics: West Nile virus, telepsychiatry,
  cancer incidence and search in Germany, neurological disease searches, substance use, diet,
  autoimmune encephalitis, and two reviews).
- Naik, Johnson and Johnson (2021), *J Med Internet Res* 23:e27052: after Chadwick Boseman's
  death, daily views of the English "Colorectal cancer" article were 1,979% above the forecast for
  two months (547,354 excess views). Sajjadi et al. (2021), *JMIR Infodemiology* 1:e29387, studied
  the same event with search trends.
- Gianfredi et al. (2023), *Int J Environ Res Public Health* 20:2106: Google Trends and Italian
  Wikipedia views after Fedez announced pancreatic cancer.
- Cummins, Miller and Geller (2024), *JAAD Int* 16:26–28 (Jimmy Buffett, Merkel cell carcinoma);
  Kluger (2026), *Acta Dermatovenerol Alp Pannonica Adriat* 35:45–49 (Gordon Ramsay, basal cell
  carcinoma: a 218% rise in daily views of the article in several languages); Deriss, Stingl and
  Kibbi (2026), *J Clin Aesthet Dermatol* 19:13–14 (the Kardashians and melanoma).
- Lan et al. (2021), *BMC Oral Health*: Google, Wikipedia and Twitter interest in oral cancer in
  28 EU countries, 2004 to 2019, against public health programs.

**The "Angelina Jolie effect".** Juthe, Zaharchuk and Wang (2015), *Genet Med* 17:545–553,
counted views of NCI's own web pages (69,225 views of the Preventive Mastectomy fact sheet on
2013-05-14, 795 times the previous Tuesday), not Wikipedia.

**Awareness months: Google Trends only.** Every awareness-month study found uses Google Trends
(relative numbers): Glynn et al. (2011, *BMC Cancer*), Cohen et al. (2020, *ecancermedicalscience*,
13 cancers), Patel et al. (2020, *Urology*), Nishimura et al. (2022, *Cancers*), Hagiya et al.
(2022, *Sci Rep*, Japan), Vasconcellos-Silva et al. (2017) and Quintanilha et al. (2019) for
Brazil, Bhagavathula et al. (2023, *Cureus*), Ramadan et al. (2024, *JMIR Cancer*),
Hernández-Félix et al. (2026, *J Cancer Policy*, Mexico), Gajdács et al. (2026, *Med Sci*,
Hungary). Liu et al. (2024, *Prev Med*) compared news, Twitter and Google Trends around
colorectal cancer events, awareness months and screening guideline changes included. No study
of awareness months or screening guideline changes with Wikipedia page views was found.

**Reviews.** Kamiński et al. (2023), *J Med Internet Res* 25:e47582, systematically reviewed
oncology studies that use Google Trends (PubMed search of 2022-08-01) and describes their
biases. Alibudbud (2023), *Front Big Data* 6:1199060, reviewed 29 studies that use Wikipedia page
views for health research, most from high-income countries.

**Wikipedia as a health information source.** Laurent and Vickers (2009), *J Am Med Inform
Assoc* 16:471–479; Heilman et al. (2011), *J Med Internet Res* 13:e14; Heilman and West (2015),
*J Med Internet Res* 17:e62 (medical readership across language editions, 2013); Smith (2020),
*PLoS One* 15:e0228786 (scoping review). For disease surveillance with page views: McIver and
Brownstein (2014) and Generous et al. (2014), both *PLoS Comput Biol*.

## Is a maintained, multilingual cancer attention dataset still new?

Yes. Nothing found is at once **living, about cancer, multilingual and public**. The living
resources are either English-only medical lists that overwrite themselves each week or month
(WP:MED1000, the weekly top 5,000), general top-100 lists, or tools (Pageviews Analysis) that
leave each researcher to build and keep their own article list. The closest dataset
(Arroyo-Machado, Rafols and Díaz-Faes, 2026) covers diseases monthly from 2016 to 2023 and stops
there; it has no screening tests, treatments, country figures or events. The cancer literature
is a series of one-off event studies, mostly on Google Trends, whose relative numbers cannot be
added up or compared across studies; the few that use Wikipedia pull a handful of English or
Italian articles once. What is still missing is a daily, exact-count, multilingual series for a
documented set of cancers, screening tests and treatments, kept up to date, with Wikimedia's
privacy-protected country figures and a calendar of the events that move attention. This sweep
has limits: it read titles and descriptions, not every record; Kaggle, Dataverse and OSF were
searched by keyword only; and the PubMed connector was not available, so PubMed was searched
through Europe PMC.
