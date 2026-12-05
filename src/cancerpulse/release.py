"""The release pack, built and checked locally: Parquet and CSV files, the easy-access files,
the data card (a draft until the maintainer approves a release), the licenses, the citation
file, the field list, a manifest and the cover. Nothing here uploads anything.

Layout of a pack (``data/build/release/<version>/``)::

    README.md                 the data card (Hugging Face front matter), marked DRAFT
    LICENSES.md  CITATION.cff  fields.csv  manifest.json  cover.png
    00_start_here.csv         one row per topic: views per year, all Wikipedias
    00_start_here.xlsx        a small workbook: read me, topics by year, a daily sample,
                              the calendar, the fields
    data/<table>.parquet      the small tables; views_language_daily by year
                              (data/views_language_daily_<year>.parquet)
    csv/<table>.csv           the same as CSV; views_language_daily by year

``check`` covers every rule of the release (see :func:`check`).
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
from collections.abc import Callable
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as pacsv
import pyarrow.parquet as pq

from cancerpulse import __version__, cover
from cancerpulse.schema import ARROW, COUNTRY_THRESHOLD, TABLES

DATASET = "obadakr/cancerpulse"
REPO_URL = "https://github.com/obadaKraishan/cancerpulse"
CC0 = "CC0-1.0"
SMALL_TABLES = ("topics", "series", "totals_daily", "views_country_daily", "calendar")
YEARLY = "views_language_daily"
FIXED_FILES = (
    "README.md", "LICENSES.md", "CITATION.cff", "fields.csv", "manifest.json", "cover.png",
    "00_start_here.csv", "00_start_here.xlsx",
)  # fmt: skip
NAME_RE = re.compile(r"^(data|csv)/[a-z_]+(_(19|20)\d{2})?\.(parquet|csv)$")
PEOPLE = re.compile(r"person|people|public_figure|patient|user_name|username", re.I)
NOT_MEDICAL = "Not medical advice"
WRITE = pacsv.WriteOptions(include_header=True, quoting_style="needed")

Say = Callable[[str], None]

# --- the fields ---------------------------------------------------------------------------

_D = "a date, YYYY-MM-DD (UTC day)"
_Q = "Q followed by digits"
_P = "<language code>.wikipedia"
FIELDS: list[tuple[str, str, str, str]] = [
    # table, column, meaning, allowed values
    ("topics", "qid", "The Wikidata item followed.", _Q),
    ("topics", "kind", "What the item is.", "cancer, screening, treatment, prevention"),
    ("topics", "label_en", "Wikidata's English label.", "text, may be empty"),
    ("topics", "en_title", "The English Wikipedia article's title.", "text, may be empty"),
    ("topics", "icd10", "The item's ICD-10 codes in chapter C, '|'-separated.", "codes"),
    ("topics", "icd10cm", "The item's ICD-10-CM codes in chapter C, '|'-separated.", "codes"),
    ("topics", "icd11", "The item's ICD-11 codes in blocks 2A to 2D, '|'-separated.", "codes"),
    ("topics", "wikipedias", "Wikipedias with an article on the item in this release.", ">= 1"),
    ("topics", "few_wikipedias", "An article in fewer than 5 Wikipedias (flagged, kept).",
     "1 or 0; true or false in Parquet"),
    ("topics", "selected_by", "The rule that chose the item.",
     "icd10_c, icd10cm_c, icd11_malignant, seed_list"),
    ("topics", "provenance",
     "How the row was chosen: rule_selected (selected by a fixed rule from Wikidata's "
     "human-edited items; no language model chose them) or llm_drafted_human_validated (a "
     "language model drafted the row from the seed list and a person checked it).",
     "rule_selected, llm_drafted_human_validated, llm_drafted_human_edited"),
    ("topics", "model", "The language model that drafted the row, with its license.",
     "text, empty for rule_selected rows"),
    ("series", "qid", "The topic.", _Q),
    ("series", "project", "The Wikipedia.", _P),
    ("series", "title", "The article's title when its views were read.", "text"),
    ("series", "core", "One of the 23 Wikipedias with 100 or more topics.", "1 or 0"),
    ("series", "status", "The API's answer: 404 means the title had no views at all.", "200, 404"),
    ("series", "first_day", "The first day with views; the series' rows start here.", _D),
    ("series", "last_day", "The last day of the series.", _D),
    ("series", "rows", "Days in the series, first_day to last_day.", ">= 0"),
    ("series", "total_views", "The sum of the series' views.", ">= 0"),
    ("series", "late_start", "The first day with views is after 2015-07-31.", "1 or 0"),
    ("series", "rename_checked", "The move log was read for this series.", "1 or 0"),
    ("series", "renamed", "The article was moved to this title inside the span.", "1 or 0"),
    ("series", "old_titles", "Old titles whose views are joined, '|'-separated.", "text"),
    ("views_language_daily", "date", "The day.", _D),
    ("views_language_daily", "qid", "The topic.", _Q),
    ("views_language_daily", "project", "The Wikipedia.", _P),
    ("views_language_daily", "views",
     "Views of the article that day by people (agent user, all access), exact. 0 is a day "
     "with no views.", ">= 0"),
    ("totals_daily", "date", "The day.", _D),
    ("totals_daily", "project", "The Wikipedia.", _P),
    ("totals_daily", "views", "All views of the Wikipedia that day by people (agent user).",
     ">= 0"),
    ("views_country_daily", "date", "The day (from 2023-02-06).", _D),
    ("views_country_daily", "qid", "The topic.", _Q),
    ("views_country_daily", "project", "The Wikipedia.", _P),
    ("views_country_daily", "country", "The country, ISO 3166-1 alpha-2.", "two capital letters"),
    ("views_country_daily", "page_id",
     "The page the file counts. From 2026-07-24 a few English items appear under two pages on "
     "the same day; both rows are kept as published and must not be added.", ">= 1"),
    ("views_country_daily", "views_dp",
     "Wikimedia's differentially private count, as published: noisy, and only where it passed "
     "the release threshold (90 views for lower-risk countries, 550 or 1,000 for medium and "
     "higher-risk ones). A missing row is not a zero.", ">= 90"),
    ("views_country_daily", "release_threshold",
     "The lowest release threshold of the source: 90 views.", "90"),
    ("calendar", "event_id", "The event's id: kind, date and a slug of its name.", "text"),
    ("calendar", "kind", "What the event is.", "awareness_month, guideline, approval"),
    ("calendar", "name", "The event's name as its source gives it.", "text"),
    ("calendar", "start", "The event's day, or its first day.", _D),
    ("calendar", "end", "The last day of a month-long event; empty otherwise.", _D),
    ("calendar", "country", "The country the event belongs to.", "US"),
    ("calendar", "body", "Who set or published it.", "text"),
    ("calendar", "source_url", "The source's own page.", "https URL"),
    ("calendar", "source_date", "The date the source gives (signing, statement, notice).", _D),
    ("calendar", "retrieved", "When the page was read.", _D),
    ("calendar", "topics", "Topics the event's name or notice names, '|'-separated.", _Q),
    ("calendar", "read_from", "An archived copy of the source page it was read from.",
     "https URL, may be empty"),
    ("calendar", "provenance", "Who wrote the row.", "human_written"),
    ("calendar", "model", "Empty: no model wrote these rows.", "empty"),
]  # fmt: skip


def type_words(t: pa.DataType) -> str:
    if pa.types.is_date32(t):
        return "date"
    if pa.types.is_integer(t):
        return "integer"
    if pa.types.is_boolean(t):
        return "boolean"
    return "string"


def fields_rows() -> list[list[str]]:
    rows = []
    known = {(t, c): (m, a) for t, c, m, a in FIELDS}
    for table in TABLES:
        for f in ARROW[table]:
            meaning, allowed = known[(table, f.name)]
            rows.append([table, f.name, type_words(f.type), meaning, allowed, "CC0 1.0"])
    return rows


# --- writing ------------------------------------------------------------------------------


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _csv(table: pa.Table, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text_cols = []
    for f in table.schema:
        col = table[f.name]
        if pa.types.is_boolean(f.type):
            col = pc.cast(col, pa.int8())
        text_cols.append(col)
    pacsv.write_csv(pa.table(dict(zip(table.column_names, text_cols, strict=True))), path, WRITE)


def years_of(table: pa.Table) -> list[int]:
    if table.num_rows == 0:
        return []
    lo, hi = pc.min(table["date"]).as_py(), pc.max(table["date"]).as_py()
    return list(range(lo.year, hi.year + 1))


def start_here(tables_dir: Path, end: date) -> pa.Table:
    """One row per topic: its views in each year, summed over every Wikipedia."""
    lang = pq.read_table(tables_dir / f"{YEARLY}.parquet", columns=["date", "qid", "project",
                                                                     "views"])  # fmt: skip
    year = pc.year(lang["date"])
    by = pa.table({"qid": lang["qid"], "year": year, "views": lang["views"],
                   "en": pc.if_else(pc.equal(lang["project"], "en.wikipedia"), lang["views"], 0)})  # fmt: skip
    agg = by.group_by(["qid", "year"]).aggregate([("views", "sum"), ("en", "sum")])
    per: dict[str, dict[int, int]] = {}
    en: dict[str, int] = {}
    for r in agg.to_pylist():
        per.setdefault(r["qid"], {})[r["year"]] = r["views_sum"]
        en[r["qid"]] = en.get(r["qid"], 0) + r["en_sum"]
    topics = pq.read_table(tables_dir / "topics.parquet").to_pylist()
    years = list(range(2015, end.year + 1))
    rows = []
    for t in topics:
        v = per.get(t["qid"], {})
        total = sum(v.values())
        row = {"qid": t["qid"], "kind": t["kind"], "name": t["en_title"] or t["label_en"] or "",
               "wikipedias": t["wikipedias"], "few_wikipedias": int(t["few_wikipedias"]),
               "views_all_years": total,
               "english_share": round(en.get(t["qid"], 0) / total, 4) if total else None}  # fmt: skip
        for y in years:
            label = f"views_{y}" + ("_from_jul" if y == 2015 else "")
            label += f"_to_{end:%b%d}".lower() if y == end.year else ""
            row[label] = v.get(y, 0)
        rows.append(row)
    rows.sort(key=lambda r: (-r["views_all_years"], r["qid"]))
    return pa.Table.from_pylist(rows)


def write_workbook(path: Path, start: pa.Table, tables_dir: Path, end: date, sample_days: int,
                   readme: list[str]) -> None:  # fmt: skip
    """The small workbook: read me, topics by year, a daily sample, the calendar, the fields."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Read me"
    for i, line in enumerate(readme, start=1):
        ws.cell(row=i, column=1, value=line)
    ws["A1"].font = Font(bold=True, size=13)
    ws.column_dimensions["A"].width = 110

    def sheet(title: str, header: list[str], rows: list[list[Any]]) -> None:
        s = wb.create_sheet(title)
        s.append(header)
        for c in s[1]:
            c.font = Font(bold=True)
        for r in rows:
            s.append(r)
        s.freeze_panes = "A2"

    sheet("Topics by year", start.column_names,
          [[r[c] for c in start.column_names] for r in start.to_pylist()])  # fmt: skip
    top = [r["qid"] for r in start.to_pylist() if r["kind"] == "cancer"][:5]
    lang = pq.read_table(tables_dir / f"{YEARLY}.parquet",
                         filters=[("project", "=", "en.wikipedia"), ("qid", "in", top)])  # fmt: skip
    first = date.fromordinal(end.toordinal() - sample_days + 1)
    lang = lang.filter(pc.greater_equal(lang["date"], pa.scalar(first, pa.date32())))
    sheet(f"Daily sample (en, last {sample_days} days)", ["date", "qid", "project", "views"],
          [[r["date"], r["qid"], r["project"], r["views"]] for r in
           lang.sort_by([("qid", "ascending"), ("date", "ascending")]).to_pylist()])  # fmt: skip
    cal = pq.read_table(tables_dir / "calendar.parquet")
    cols = ["start", "end", "kind", "name", "body", "source_url", "topics"]
    sheet("Calendar", cols, [[r[c] for c in cols] for r in cal.to_pylist()])
    sheet("Fields", ["table", "column", "type", "meaning", "allowed_values", "license"],
          fields_rows())  # fmt: skip
    wb.save(path)


def build(
    tables_dir: Path,
    out: Path,
    version: str,
    end: date,
    topic_set: str,
    facts: dict[str, Any],
    citation: Path,
    say: Say = print,
    sample_days: int = 90,
) -> dict[str, Any]:
    """Write the pack into ``out`` (which must not exist) and return its manifest."""
    if out.exists():
        raise FileExistsError(f"{out} exists; a pack is built once. Move it aside first.")
    out.mkdir(parents=True)
    (out / "data").mkdir()
    (out / "csv").mkdir()
    files: list[dict[str, Any]] = []

    def add(rel: str, table: str | None, rows: int | None) -> None:
        p = out / rel
        files.append({"path": rel, "bytes": p.stat().st_size, "sha256": sha256(p),
                      "table": table, "rows": rows, "license": CC0 if table else None})  # fmt: skip

    rows: dict[str, int] = {}
    for name in SMALL_TABLES:
        t = pq.read_table(tables_dir / f"{name}.parquet")
        pq.write_table(t, out / "data" / f"{name}.parquet", compression="zstd")
        add(f"data/{name}.parquet", name, t.num_rows)
        _csv(t, out / "csv" / f"{name}.csv")
        add(f"csv/{name}.csv", name, t.num_rows)
        rows[name] = t.num_rows
    lang = pq.read_table(tables_dir / f"{YEARLY}.parquet")
    rows[YEARLY] = lang.num_rows
    year = pc.year(lang["date"])
    for y in years_of(lang):
        part = lang.filter(pc.equal(year, y))
        pq.write_table(part, out / "data" / f"{YEARLY}_{y}.parquet", compression="zstd")
        add(f"data/{YEARLY}_{y}.parquet", YEARLY, part.num_rows)
        _csv(part, out / "csv" / f"{YEARLY}_{y}.csv")
        add(f"csv/{YEARLY}_{y}.csv", YEARLY, part.num_rows)
        say(f"pack: {YEARLY} {y}: {part.num_rows:,} rows")
    del lang
    start = start_here(tables_dir, end)
    _csv(start, out / "00_start_here.csv")
    add("00_start_here.csv", "topics", start.num_rows)
    facts = {**facts, "rows": rows, "version": version, "end": end.isoformat(),
             "topic_set": topic_set, "start_columns": start.column_names}  # fmt: skip
    write_workbook(out / "00_start_here.xlsx", start, tables_dir, end, sample_days,
                   readme_lines(facts))  # fmt: skip
    add("00_start_here.xlsx", None, None)
    with (out / "fields.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["table", "column", "type", "meaning", "allowed_values", "license"])
        w.writerows(fields_rows())
    add("fields.csv", None, None)
    (out / "LICENSES.md").write_text(licenses_text(), encoding="utf-8")
    add("LICENSES.md", None, None)
    (out / "CITATION.cff").write_text(citation.read_text(encoding="utf-8"), encoding="utf-8")
    add("CITATION.cff", None, None)
    (out / "cover.png").write_bytes(cover.TRACKED.read_bytes())
    add("cover.png", None, None)
    (out / "README.md").write_text(card_text(facts, files), encoding="utf-8")
    add("README.md", None, None)
    manifest = {
        "dataset": DATASET,
        "version": version,
        "draft": True,
        "built": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "code": {"package": "cancerpulse", "version": __version__},
        "span": {"start": "2015-07-01", "end": end.isoformat()},
        "country_span_start": "2023-02-06",
        "topic_set": topic_set,
        "country_release_threshold": COUNTRY_THRESHOLD,
        "rows": rows,
        "files": sorted(files, key=lambda f: f["path"]),
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1, default=str) + "\n",
                                       encoding="utf-8")  # fmt: skip
    return manifest


# --- texts --------------------------------------------------------------------------------


def readme_lines(f: dict[str, Any]) -> list[str]:
    return [
        f"CancerPulse {f['version']} (DRAFT): daily attention to cancer topics on Wikipedia",
        "",
        f"{NOT_MEDICAL}. These files count how often Wikipedia articles about cancers, screening",
        "tests, treatments and vaccines were read. They say nothing about anyone's health, and",
        "they hold no data about readers and no people.",
        "",
        f"Span: 2015-07-01 to {f['end']} (language series); 2023-02-06 on (country table).",
        f"Topic set {f['topic_set']}: {f['topics']} topics in {f['wikipedias']} Wikipedias, "
        f"{f['series']} article series.",
        "",
        "Sheets: Topics by year (one row per topic, views per year in every Wikipedia), a daily",
        "sample (five much-read cancers in English), the calendar (US awareness months, USPSTF",
        "recommendations, FDA approvals) and the fields of every table.",
        "",
        "The country table: Wikimedia's differentially private counts, used as published. A",
        "page appears for a country only when its noisy count passed the release threshold of",
        "90 views (550 or 1,000 for medium and higher-risk countries). A missing row is not a",
        "zero. Most topics never pass it.",
        "",
        "License: CC0 1.0 for the data (see LICENSES.md).",
    ]


def licenses_text() -> str:
    return """# Licenses

**DRAFT.** Nothing has been released yet.

## The data: CC0 1.0

Every data file in this pack (`data/`, `csv/`, `00_start_here.csv`, `00_start_here.xlsx`,
`fields.csv`) is dedicated to the public domain under
[CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/). The sources allow it:

| Table | Source | The source's terms |
|---|---|---|
| `views_language_daily`, `totals_daily`, `series` | Wikimedia Analytics API (page views) | "Data provided by the API is available under the CC0 1.0 license" |
| `views_country_daily` | Wikimedia's differentially private `country_project_page` files | The dumps license page: "All Analytics datasets are available under the Creative Commons Zero (CC0) public domain dedication, unless otherwise specified." |
| `topics` | Wikidata | "All structured data (i.e. the main, Property, Lexeme, and EntitySchema namespaces) is released into the public domain under Creative Commons Zero." |
| `calendar` | US Federal Register and GovInfo (presidential proclamations), the USPSTF, the FDA | Dates, names and links only, from US federal pages; no text of these pages is copied beyond names. |

Article titles are names of Wikipedia articles; no article text is included.

## The code: Apache-2.0

The software that builds these files (https://github.com/obadaKraishan/cancerpulse) is
licensed under the Apache License, Version 2.0.

## Marks

Wikipedia and Wikimedia are trademarks of the Wikimedia Foundation. CancerPulse is an
independent project and is not endorsed by or affiliated with the Wikimedia Foundation, the
US federal government, the USPSTF, the FDA or the National Cancer Institute.
"""


def _mb(n: int) -> str:
    return f"{n / 1e6:,.1f} MB"


def card_text(f: dict[str, Any], files: list[dict[str, Any]]) -> str:
    rows = f["rows"]
    parquet_bytes = sum(x["bytes"] for x in files if x["path"].endswith(".parquet"))
    csv_bytes = sum(x["bytes"] for x in files if x["path"].startswith("csv/"))
    configs = "\n".join(
        f'  - config_name: {t}\n    data_files: "data/{t}{"_*" if t == YEARLY else ""}.parquet"'
        for t in TABLES
    )
    return f"""---
license: cc0-1.0
pretty_name: CancerPulse
language:
  - multilingual
tags:
  - wikipedia
  - pageviews
  - cancer
  - public-attention
  - health-communication
size_categories:
  - 10M<n<100M
configs:
{configs}
---

# CancerPulse (DRAFT, {f["version"]})

**{NOT_MEDICAL}.** CancerPulse counts how often Wikipedia articles about cancers, screening
tests, treatments and vaccines were read, each day and in each language. It measures attention
to pages, not health: it says nothing about illness, risk, screening or treatment, holds no data
about readers, and collects no people.

**DRAFT: not released.** This card is checked locally; nothing is published until the
maintainer approves a release.

## What is in it

| Table | Rows | What a row is |
|---|---|---|
| `topics` | {rows["topics"]:,} | a Wikidata item: {f["kinds"]} |
| `series` | {rows["series"]:,} | an article on a topic in one Wikipedia ({f["wikipedias"]} Wikipedias) |
| `views_language_daily` | {rows["views_language_daily"]:,} | views of a series on a day, 2015-07-01 to {f["end"]} (exact; agent `user`) |
| `totals_daily` | {rows["totals_daily"]:,} | all views of a Wikipedia on a day (the denominator) |
| `views_country_daily` | {rows["views_country_daily"]:,} | a series, a country and a day where Wikimedia's noisy count passed the **90-view** threshold (thin) |
| `calendar` | {rows["calendar"]:,} | a dated US event: awareness month, USPSTF final recommendation, FDA approval |

Files: Parquet in `data/` ({_mb(parquet_bytes)}; `views_language_daily` by year) and the same
as CSV in `csv/` ({_mb(csv_bytes)}, by year). Start with `00_start_here.csv` (one row per topic,
views per year) or `00_start_here.xlsx` (a small workbook); `fields.csv` explains every column.

## How it was made

- **Topics** (set {f["topic_set"]}): items with a malignant-neoplasm code (ICD-10 chapter C,
  ICD-10-CM C, ICD-11 2A to 2D) and at least one Wikipedia article; screening tests, treatments
  and two vaccines from a reviewed seed list. A person reviewed every row a language model
  drafted ({f["review"]}). Topics with articles in fewer than 5 Wikipedias are kept and
  flagged. Named drugs wait for a later version.
- **Language series:** the Wikimedia Analytics API, per article, daily, all access, agent
  `user`, from 2015-07-01. The API leaves out days without views; inside a series they are 0.
  A series starts on its first day with views. Articles renamed inside the span were checked in
  the move log where the budget allowed ({f["renames"]}); joined old titles are listed.
- **Totals:** each Wikipedia's daily views (agent `user`), to read a topic's share.
- **Country table:** Wikimedia's differentially private `country_project_page` files from
  2023-02-06, used as published. A row exists only when the noisy count passed the release
  threshold: **90 views** for lower-risk countries (550 or 1,000 for medium and higher-risk
  ones). **A missing row is not a zero**; noise is never removed and nothing is filled in.
  {f["country"]}
- **Calendar:** {f["calendar"]}

## Read with care

- **Attention to pages, not health.** Page views follow search engines, apps, news and bots.
- **Redirects are not added.** Readers who arrive through another title (a redirect) are not
  counted in a series; the pilot measured 1.3% of English views for breast cancer and 2.1% for
  lung cancer.
- **Bot detection changed in 2026.** Wikimedia reclassified traffic as automated with a new
  system and applied it back to 2026-06-20 in the API's daily data; human views from that date
  on are counted under the new rules. {f["shift"]}
- **Languages are not countries**, and the country counts are noisy, thresholded and count
  unique views per device; never add or subtract them from the language counts.
- **The calendar is US-centred** (its open primary sources are US agencies) and incomplete; FDA
  does not announce every approval.

## Licenses

Data: CC0 1.0. Code: Apache-2.0 ({REPO_URL}). See `LICENSES.md`.

## Citation

See `CITATION.cff`.

## Open points before release

{f["open_points"]}

Wikipedia and Wikimedia are trademarks of the Wikimedia Foundation. CancerPulse is an
independent project and is not endorsed by or affiliated with the Wikimedia Foundation.
"""


# --- the check ----------------------------------------------------------------------------


def check(pack: Path, raw: Path | None = None) -> list[str]:
    """Every rule of the release, on a built pack (and, given ``raw``, its raw file names)."""
    problems: list[str] = []
    manifest_path = pack / "manifest.json"
    if not manifest_path.exists():
        return ["manifest.json is missing"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    listed = {f["path"]: f for f in manifest["files"]}
    present = {p.relative_to(pack).as_posix() for p in pack.rglob("*") if p.is_file()}
    for rel in sorted(present - set(listed) - {"manifest.json"}):
        problems.append(f"{rel}: not in the manifest")
    for rel, f in listed.items():
        p = pack / rel
        if not p.exists():
            problems.append(f"{rel}: in the manifest but missing")
            continue
        if p.stat().st_size != f["bytes"] or sha256(p) != f["sha256"]:
            problems.append(f"{rel}: size or SHA-256 differs from the manifest")
        if rel not in FIXED_FILES and not NAME_RE.match(rel):
            problems.append(f"{rel}: a file name that is not a table name (names carry ids)")
        if PEOPLE.search(rel):
            problems.append(f"{rel}: a file about people")
    # tables: rows, people, the country rules
    by_table: dict[str, int] = {}
    for rel, f in listed.items():
        if rel.endswith(".parquet"):
            t = pq.read_table(pack / rel)
            if t.num_rows != f["rows"]:
                problems.append(f"{rel}: {t.num_rows} rows, the manifest says {f['rows']}")
            by_table[f["table"]] = by_table.get(f["table"], 0) + t.num_rows
            for col in t.column_names:
                if PEOPLE.search(col):
                    problems.append(f"{rel}: column {col!r} is about people")
            if f["table"] == "views_country_daily" and t.num_rows:
                if pc.min(t["views_dp"]).as_py() < COUNTRY_THRESHOLD or t["views_dp"].null_count:
                    problems.append(f"{rel}: a country row below 90 views, a zero or a gap")
                if not pc.all(pc.equal(t["release_threshold"], COUNTRY_THRESHOLD)).as_py():
                    problems.append(f"{rel}: release_threshold is not 90 on every row")
        if rel.startswith("csv/"):
            n = sum(1 for _ in (pack / rel).open(encoding="utf-8")) - 1
            if n != f["rows"]:
                problems.append(f"{rel}: {n} CSV lines, the manifest says {f['rows']}")
    for table, n in manifest.get("rows", {}).items():
        if by_table.get(table) != n:
            problems.append(f"{table}: {by_table.get(table)} rows in Parquet, expected {n}")
    if set(manifest.get("rows", {})) != set(TABLES):
        problems.append("the pack's tables are not exactly the release tables")
    # texts
    card = (pack / "README.md").read_text(encoding="utf-8") if (pack / "README.md").exists() else ""
    if "DRAFT" not in card:
        problems.append("README.md: not marked DRAFT")
    if NOT_MEDICAL not in card.split("\n## ")[0]:
        problems.append("README.md: 'Not medical advice' is not at the top")
    if "license: cc0-1.0" not in card:
        problems.append("README.md: the license is not cc0-1.0")
    if "**90-view**" not in card or "**90 views**" not in card or "not a zero" not in card:
        problems.append("README.md: the 90-view threshold or 'a missing row is not a zero' "
                        "is not stated")  # fmt: skip
    if "collects no people" not in card:
        problems.append("README.md: does not say that no people are collected")
    lic = (
        (pack / "LICENSES.md").read_text(encoding="utf-8")
        if (pack / "LICENSES.md").exists()
        else ""
    )
    if "CC0 1.0" not in lic or "Apache License, Version 2.0" not in lic:
        problems.append("LICENSES.md: CC0 1.0 for the data and Apache-2.0 for the code")
    fields = (
        (pack / "fields.csv").read_text(encoding="utf-8") if (pack / "fields.csv").exists() else ""
    )
    if "release threshold (90 views" not in fields:
        problems.append("fields.csv: the country threshold is not stated")
    xlsx = pack / "00_start_here.xlsx"
    if xlsx.exists():
        from openpyxl import load_workbook

        wb = load_workbook(xlsx, read_only=True)
        text = " ".join(str(r[0] or "") for r in wb["Read me"].iter_rows(values_only=True))
        wb.close()
        if "90 views" not in text or NOT_MEDICAL not in text:
            problems.append("00_start_here.xlsx: the read-me sheet lacks the threshold or notice")
    png = pack / "cover.png"
    if png.exists() and (cover.png_size(png) != (560, 280) or png.read_bytes() != cover.render()):
        problems.append("cover.png: not the drawn cover (560 x 280)")
    if raw is not None:
        problems += raw_name_problems(raw)
    return problems


RAW_NAME = re.compile(r"^(Q[1-9][0-9]*(\.old-[0-9a-f]{8})?|[a-z0-9-]+\.wikipedia)\.json\.gz$")


def raw_name_problems(raw: Path) -> list[str]:
    """Raw answers are named by Wikidata id or Wikipedia, never by title."""
    out = []
    for folder in ("views", "totals"):
        for p in (raw / folder).rglob("*.gz") if (raw / folder).exists() else []:
            if not RAW_NAME.match(p.name):
                out.append(f"raw {p.relative_to(raw)}: not named by id")
                if len(out) >= 5:
                    return out
    return out
