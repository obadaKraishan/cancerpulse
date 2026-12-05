# The topic set

**Topic set v1 is frozen** (`data/topics/v1/`, section 5) after the maintainer's review of the
first build. The first build's files stay as the candidates the review started from:
`data/topics/topics.csv` (one row per Wikidata item), `data/topics/languages.csv` (topics with
an article in each Wikipedia) and `data/topics/seed.csv` (the seed list a language model
drafted); `data/topics/exclude.csv` holds the reviewed exclusions. Every row carries
`provenance`.

## 1. How items are chosen

| Kind | Rule | Source | Items |
|---|---|---|---|
| **Cancers** | An ICD-10 code (P494) or an ICD-10-CM code (P4229) in chapter C (malignant neoplasms, `^C[0-9]`), or an ICD-11 code (P7807) in blocks 2A to 2D (malignant neoplasms), **and** at least one Wikipedia article | One query on the Wikidata Query Service (2026-12-04) | 725 items carry such a code; **361** have an article and pass the two filters below |
| | plus general topics from the seed list: Cancer, Neoplasm, Metastasis, Childhood cancer, Carcinoma (those not already found by code) | Seed list | **363** cancer topics in all |
| **Screening tests** | Seed list of English titles (cancer screening, mammography, Pap test, colonoscopy, PSA, lung cancer screening, BRCA mutation, liquid biopsy and others) | Resolved on the English Wikipedia's API (redirects followed), then one query for the articles | **21** (3 titles had no article: "Stool DNA test", "Skin cancer screening", "Multi-cancer early detection") |
| **Treatments** (classes) | Seed list: chemotherapy, radiation therapy, cancer immunotherapy, targeted therapy, hormonal therapy, surgery types, stem-cell transplantation, CAR T cells, checkpoint inhibitors, palliative care, alternative cancer treatments and others | As above | **24** |
| **Named drugs** (an option) | Seed list of 32 widely used cancer drugs (pembrolizumab, nivolumab, trastuzumab, tamoxifen, cisplatin …) | As above | **32** |

Two filters on the cancer query, both recorded:
- **Not articles:** 23 items are navigation templates (for example "Template:Tumors") that carry
  ICD codes on Wikidata; items whose English title or label is in the Template, Category,
  Portal, Wikipedia or Module namespace are dropped by rule.
- **Wikidata errors:** 6 items carry a C code but are not cancers (hippocampus, Hürthle cell,
  type IV hypersensitivity, the Philadelphia chromosome, and two HPV vaccines);
  `data/topics/exclude.csv` lists them with a reason. 23 more items have no cancer word in
  their label; most are cancers (for example Paget's disease of the breast, Erdheim–Chester
  disease, linitis plastica) and stay, but a few look doubtful (Adie–Critchley syndrome, "human
  herpesvirus 8 infectious disease") and wait for review.

**Named drugs, a wider option.** A third query counts the items given as "drug or therapy used
for treatment" (P2176) of the cancer items: **219** drugs, 85 of them named for 3 or more cancers
(doxorubicin 19, cyclophosphamide 18, cisplatin 17, methotrexate 17 …). This list
(`data/interim/topics/drug_candidates.csv`) could replace the hand-made 32 with a rule.

**Provenance.** Rows found by the code query carry `rule_selected`: selected by a fixed rule from
Wikidata's human-edited items, and no language model chose them (until version 0.1.0 they were
labeled `human_written`). Seed rows and the exclusion list were drafted by a language model and
carry `llm_generated_unreviewed` with the model's name until the maintainer reviews them; after
the review, kept seed rows are `llm_drafted_human_validated` (a language model drafted the row, a
name and its Wikidata item, and the maintainer checked each one). [licenses.md](licenses.md)
records why these rows may be published.

## 2. Articles in each language

The articles are the items' Wikipedia sitelinks, taken from the same queries
(`data/interim/topics/titles.csv`, 7,031 rows: 5,026 for cancers, 524 for screening tests, 639
for treatments, 842 for named drugs).

| Topics with an article in a Wikipedia | Wikipedias | Article series (topic × Wikipedia) |
|---|---|---|
| at least 1 | 207 | 7,031 |
| at least 10 | 91 | 6,703 |
| at least 20 | 70 | 6,391 |
| at least 50 | 42 | 5,428 |
| at least 100 | 23 | 4,111 |
| at least 150 | 13 | 2,915 |

The 40 Wikipedias with most topics (all kinds): English 389, Arabic 327, German 238, French 236,
Spanish 229, Italian 225, Portuguese 206, Polish 196, Persian 176, Russian 176, Chinese 174,
Japanese 172, Korean 171, Finnish 136, Ukrainian 136, Catalan 135, Dutch 125, Vietnamese 115,
Hebrew 114, Serbian 114, Armenian 111, Indonesian 106, Turkish 104, Swedish 95, Czech 93, Simple
English 93, Slovenian 88, Odia 87, Greek 79, Romanian 70, Galician 68, Basque 66, Norwegian 65,
Bosnian 62, Croatian 62, Thai 61, Tamil 58, Serbo-Croatian 57, Lithuanian 55, Hungarian 54.

How many Wikipedias each item has (cancers): 363 with at least 1, 215 with at least 5, 133 with
at least 10, 71 with at least 20, 22 with at least 50, 4 with at least 100 (Cancer 183, Breast
cancer 108, Leukemia 102, Lung cancer 102). Most cancer items are subtypes with an article in only
a few languages (median 6).

## 3. Redirects and renamed pages

The Analytics API counts views under the title a reader opened: "Redirects, particularly
redirects based on alternate spellings of a page title, aren't counted as views of the actual
page." CancerPulse follows NewsAttention's method, adapted:

- **The main series** of a topic in a language is the views of its current title (the sitelink
  on the day of the fetch). This is what Wikimedia's own tools show by default.
- **Moved pages.** When a page was renamed inside the span, its old title held the page's views
  before the move. NewsAttention reads the move log and joins the series at the move date (the
  day of a move counts both titles), and flags joined series. For CancerPulse the old titles are
  found among the page's current redirects (`prop=redirects`), and a redirect counts as an old
  title only if the move log shows a move from it to the page (`list=logevents`,
  `letitle=<redirect>`). This costs one call per redirect, so it runs only for series whose
  views start late (the first day with views more than 30 days after 2015-07-01), which is what
  a move inside the span looks like. For version 0.1.0 all 1,240 late series of the 23 core
  Wikipedias were checked (765 calls): 163 were renamed (173 old titles joined), 712 show no
  rename (689 with no redirect, 23 with no move found) and 365 are new pages; the other
  Wikipedias' late series were not checked. `series.rename_check` gives each finding.
- **Old titles after the move.** As in NewsAttention, an old title that now redirects to the page
  keeps bringing readers; its views after the move are added to the series. An old title that
  became another article, a disambiguation page or nothing is left out.
- **Other redirects** (other spellings) are not added to the main series. The pilot measures the
  share of English views that arrive through them; if it is large, a second, separately labelled
  measure ("views including redirects") can be offered.
- **Wikidata changes.** An item merged into another answers under the new id; the release keeps
  the id the topic set used and records the merge.

## 4. A first list size and its languages

- **Proposed for 0.1.0:** the 363 cancers, 21 screening tests and 24 treatments (408 topics), in
  every Wikipedia that has an article: **6,189 series** without named drugs, **7,031** with them.
  One per-article call fetches a series for the whole span (2015-07-01 to now), so the backfill is
  about 6,200 to 7,000 calls, about two hours at the project's pace, run as a job.
- **Languages:** all 207 Wikipedias that have at least one article, with a core of the 23 that
  have 100 or more topics for comparisons across languages. Small Wikipedias give short, sparse
  series; they are kept and flagged rather than dropped.
- **Open for review:** the seed list (titles, and whether to add HPV vaccination as a
  "prevention" kind), the exclusion list, and whether cancer subtypes with very few articles
  (fewer than 5 Wikipedias: 148 items) belong in the first release.

## 5. Topic set v1 (frozen 2026-12-04)

Files: `data/topics/v1/topics.csv` (one row per item, with provenance and a `few_wikipedias`
flag), `data/topics/v1/series.csv` (one row per item and Wikipedia, with the article's title and
a `core` flag), `data/topics/v1/exclude.csv` and `data/topics/v1/review_counts.json`.

**The review.** The maintainer looked at every row a language model drafted or that the code
rule let in doubtfully, on a sheet with keep, drop or edit and a note:

| Rows | Kept | Dropped | Later |
|---|---|---|---|
| Seed rows: 2 general cancers, 21 screening tests, 24 treatments | 37 | 10 | |
| Seed rows: 32 named drugs | | | 32 (they wait for 0.2.0, from a rule-based list) |
| Exclusions (items with a malignant code that are not cancers) | 6 (stay out) | 0 | |
| Doubtful items let in by the code rule | 0 | 2 (now excluded) | |
| Prevention (new kind): HPV vaccine, hepatitis B vaccine | 2 | 0 | |

The dropped seed rows: biopsy, liquid biopsy and tumor markers (diagnosis and monitoring, not
screening), genetic testing (too broad), BRCA mutation (a risk factor), digital rectal
examination (a general examination), two titles that had resolved to the wrong article ("HPV
test" to the article on the infection, and "CA-125" to a California state route), alternative
cancer treatments (not an evidence-based treatment) and palliative care (supportive care). The
two doubtful items (Adie–Critchley syndrome, human herpesvirus 8 infectious disease) are not
cancers and joined the exclusion list. Kept rows are `llm_drafted_human_validated`; no row was
edited.

**v1:** 398 topics (361 cancers, 13 screening tests, 22 treatments, 2 vaccines) in 5,954 series
in 207 Wikipedias; 148 topics have an article in fewer than 5 Wikipedias (kept, flagged). The
core for comparisons is the 23 Wikipedias with 100 or more topics in the first build (`core` in
`series.csv`).

**Titles checked.** On 2026-12-04 each title was looked up on its Wikipedia: 5,893 were
articles, 42 were redirects (Wikidata sitelinks that point to a redirect, mostly a subtype
covered in a section of a broader article) and 19 no longer existed. Those 61 series are left
out of the release tables, and a topic left with no series drops out of `topics`. The one series
in Abstract Wikipedia, which renders its pages from Wikidata and is not a language edition, is
left out too.

**Released in 0.1.0:** 392 topics (355 cancers, 13 screening tests, 22 treatments, 2 vaccines) in
5,892 series in 209 Wikipedias. Six topics have no released series, because each of their
articles is a redirect: Q5446463 (fibroepithelioma of Pinkus), Q7131354 (panmyelosis), Q7315926
(respiratory tract neoplasm), Q18554919 (bone cancer), Q18967342 (African cutaneous Kaposi
sarcoma) and Q55786375 (diffuse astrocytoma).
