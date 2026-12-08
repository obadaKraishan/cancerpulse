"""The release pack, built and checked locally: Parquet tables, gzipped yearly CSV copies, the
start-here files, the data card, the licenses, the citation file, the field list, the known
breaks, a manifest and the cover. Nothing here uploads anything.

Layout of a pack (``data/build/release/<version>/``), as Hugging Face serves it::

    README.md                 the data card (front matter; the configurations point at Parquet)
    00_start_here.csv         one row per topic and month (opens in a spreadsheet)
    00_start_here.xlsx        the same with Read me, Columns, Calendar and Fields sheets
    fields.csv  known_breaks.csv  LICENSES.md  CITATION.cff  manifest.json
    cancerpulse_cover.png     the cover, drawn from the tables
    data/<table>.parquet      the main format; views_language_daily by year
                              (data/views_language_daily_<year>.parquet)
    csv/<table>.csv           topics, series, calendar
    csv/<table>/<table>-<year>.csv.gz   the three daily tables, by year

**The same rows give the same bytes.** Parquet is written by one writer with fixed options;
gzip has a fixed level, no file name and no time; the workbook's times are fixed. Each data
file's manifest entry carries ``content_sha256``, the SHA-256 of its rows as CSV text; with
``previous`` (the last version's pack), a file whose content did not change is copied from it
byte for byte, so a weekly version changes only the files whose rows changed.

The Kaggle folder (:func:`kaggle`) holds one plain CSV per table, the start-here files, the field
list and the known breaks, and no cover image. Its ``dataset-metadata.json`` carries every
setting of the Kaggle page the command line can send: the visibility (public, as the live page
is), the description (each paragraph and list item on one line, as Kaggle shows a single newline
as a line break), the tags, the sources (``userSpecifiedSources``), the update frequency, and each
file's description with its columns' descriptions (``resources``, no types). A
``kaggle datasets metadata --update`` sends every setting at once: a missing ``isPrivate`` goes
out as false, a missing ``userSpecifiedSources`` blanks the sources and a missing ``resources``
may clear the file descriptions; and it would send a cover cropped at fixed pixels (560 by 280
from the top left), so there is no cover file and no ``image`` key: the cover stays as it was set
by hand on the website.

``check`` covers every rule of the release (see :func:`check`); ``kaggle_check`` the Kaggle
folder's.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import re
import shutil
import string
import struct
from collections import Counter
from collections.abc import Callable
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as pacsv
import pyarrow.parquet as pq

from cancerpulse import __version__, breaks, starthere, tables
from cancerpulse.schema import ARROW, COUNTRY_THRESHOLD, RENAME_CHECKS, TABLES

DATASET = "obadakr/cancerpulse"
HF_URL = f"https://huggingface.co/datasets/{DATASET}"
REPO_URL = "https://github.com/obadaKraishan/cancerpulse"
#: The Zenodo DOI of the code and documents, all versions (it resolves to the latest).
ZENODO_CONCEPT_DOI = "10.5281/zenodo.24867909"
CC0 = "CC0-1.0"
#: One Parquet file and one plain CSV file each.
SMALL_TABLES = ("topics", "series", "calendar")
#: One Parquet file (views_language_daily: one a year) and gzipped CSV files by year.
DAILY_TABLES = ("views_language_daily", "totals_daily", "views_country_daily")
YEARLY_PARQUET = "views_language_daily"
START_CSV, START_XLSX = "00_start_here.csv", "00_start_here.xlsx"
FIELDS_CSV, BREAKS_CSV = "fields.csv", "known_breaks.csv"
COVER, KAGGLE_COVER = "cancerpulse_cover.png", "cancerpulse_kaggle.png"
COVER_SIZE = (1600, 800)
#: Files every pack holds beside the tables (``manifest.json`` and ``README.md`` are not in the
#: manifest, so a card-only fix leaves the manifest as it is).
DOCUMENTS = (START_CSV, START_XLSX, FIELDS_CSV, BREAKS_CSV, "LICENSES.md", "CITATION.cff", COVER)
UNLISTED = ("README.md", "manifest.json")
NAME_RE = re.compile(
    r"^(data/[a-z_]+(_(19|20)\d{2})?\.parquet"
    r"|csv/[a-z_]+\.csv"
    r"|csv/(?P<t>[a-z_]+)/(?P=t)-(19|20)\d{2}\.csv\.gz)$"
)
PEOPLE = re.compile(r"person|people|public_figure|patient|user_name|username", re.I)
NOT_MEDICAL = "Not medical advice"
WRITE = pacsv.WriteOptions(include_header=False, quoting_style="needed")
GZIP_LEVEL = 9
EXCEL_ROWS = starthere.EXCEL_ROWS
#: Headings the card must have, in this order.
CARD_HEADINGS = (
    "Start here", "What is in it", "How it was made", "Known breaks",
    "What an absent row means", "Read with care", "Updates", "Licenses", "Citation",
)  # fmt: skip

Say = Callable[[str], None]

# --- the fields ---------------------------------------------------------------------------

_D = "a date, YYYY-MM-DD (UTC day)"
_Q = "Q followed by digits"
_P = "<language code>.wikipedia"
THRESHOLD_AS_FOUND = (
    "Wikimedia's README for these files says pages with more than 90 views are released; the "
    "files hold counts of 90 or more"
)
RULE_SELECTED = (
    "selected by a fixed rule from Wikidata's human-edited items; no language model chose them"
)
SEED_DRAFTED = (
    "a language model drafted these rows (a name and its Wikidata item), and the maintainer "
    "checked each one"
)
CALENDAR_RULE = (
    "chosen by fixed rules from US federal pages, with names and dates as the sources wrote "
    "them; no model wrote them"
)
FIELDS: list[tuple[str, str, str, str]] = [
    # table, column, meaning, allowed values
    ("topics", "qid", "The Wikidata item followed.", _Q),
    ("topics", "kind", "What the item is.", "cancer, screening, treatment, prevention"),
    ("topics", "label_en", "Wikidata's English label.", "text, may be empty"),
    ("topics", "en_title", "The English Wikipedia article's title.", "text, may be empty"),
    ("topics", "icd10", "The item's ICD-10 codes in chapter C, '|'-separated.", "codes"),
    ("topics", "icd10cm", "The item's ICD-10-CM codes in chapter C, '|'-separated.", "codes"),
    ("topics", "icd11", "The item's ICD-11 codes in blocks 2A to 2D, '|'-separated.", "codes"),
    ("topics", "wikipedias", "Wikipedias with a released series on the item.", ">= 1"),
    ("topics", "few_wikipedias", "A series in fewer than 5 Wikipedias (flagged, kept).",
     "1 or 0; true or false in Parquet"),
    ("topics", "selected_by", "The rule that chose the item.",
     "icd10_c, icd10cm_c, icd11_malignant, seed_list"),
    ("topics", "provenance",
     f"How the row was chosen: rule_selected ({RULE_SELECTED}) or llm_drafted_human_validated "
     f"({SEED_DRAFTED}).",
     "rule_selected, llm_drafted_human_validated, llm_drafted_human_edited"),
    ("topics", "model", "The language model that drafted the row, with its license.",
     "text, empty for rule_selected rows"),
    ("series", "qid", "The topic.", _Q),
    ("series", "project", "The Wikipedia.", _P),
    ("series", "title", "The article's title when its views were read.", "text"),
    ("series", "core", "One of the 23 Wikipedias with 100 or more topics.", "1 or 0"),
    ("series", "status", "The API's answer: 404 means the title had no views at all.", "200, 404"),
    ("series", "first_day", "The first day with views; the series' rows start here.", _D),
    ("series", "last_day",
     "The series' last row: the span's last day (span.end in manifest.json, and on the data "
     "card) for every series with views, whether or not its views stop earlier (later days are "
     "0); empty for a series the API answered 404.", _D),
    ("series", "rows", "Days in the series, first_day to last_day.", ">= 0"),
    ("series", "total_views", "The sum of the series' views.", ">= 0"),
    ("series", "late_start", "The first day with views is after 2015-07-31.", "1 or 0"),
    ("series", "rename_check",
     "What the rename check found: renamed (old titles joined, see old_titles), "
     "no_rename_found (no redirect, or no move into the title in the move log), new_page (the "
     "article was created when its views start), not_checked (starts late, not reached), "
     "not_late (starts by 2015-07-31; nothing to check).", ", ".join(RENAME_CHECKS)),
    ("series", "old_titles", "Old titles whose views are joined, '|'-separated.", "text"),
    ("views_language_daily", "date", "The day.", _D),
    ("views_language_daily", "qid", "The topic.", _Q),
    ("views_language_daily", "project", "The Wikipedia.", _P),
    ("views_language_daily", "views",
     "Views of the article that day by people (agent user, all access), exact. 0 is a day "
     "the API listed no views, inside the series.", ">= 0"),
    ("totals_daily", "date", "The day.", _D),
    ("totals_daily", "project", "The Wikipedia.", _P),
    ("totals_daily", "views", "All views of the Wikipedia that day by people (agent user).",
     ">= 0"),
    ("totals_daily", "views_automated",
     "All views of the Wikipedia that day the API classes as automated. The 23 core "
     "Wikipedias only, from 2020-04-29 (the API's first day for this agent); empty otherwise.",
     ">= 0, may be empty"),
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
     f"higher-risk ones). {THRESHOLD_AS_FOUND}. A missing row is not a zero.", ">= 90"),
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
    ("calendar", "read_from",
     "An archived copy of the source's own page it was read from (Wayback Machine or FDA's "
     "Archive-It collection); the capture's time is in the address.", "https URL, may be empty"),
    ("calendar", "provenance", f"How the row was chosen: rule_selected ({CALENDAR_RULE}).",
     "rule_selected"),
    ("calendar", "model", "Empty: no model wrote these rows.", "empty"),
]  # fmt: skip


def type_words(t: pa.DataType) -> str:
    if pa.types.is_date32(t):
        return "date"
    if pa.types.is_integer(t):
        return "integer"
    if pa.types.is_floating(t):
        return "decimal"
    if pa.types.is_boolean(t):
        return "boolean"
    return "string"


def fields_rows() -> list[list[str]]:
    """Every column of every table, the start-here file and the known breaks."""
    rows = []
    known = {(t, c): (m, a) for t, c, m, a in FIELDS}
    for table in TABLES:
        for f in ARROW[table]:
            meaning, allowed = known[(table, f.name)]
            rows.append([table, f.name, type_words(f.type), meaning, allowed, "CC0 1.0"])
    for name, t, meaning, allowed in starthere.COLUMNS:
        rows.append(["00_start_here", name, type_words(t), meaning, allowed, "CC0 1.0"])
    for name, meaning in breaks.COLUMNS:
        kind = "string" if name in ("date", "change", "sources", "project") else "decimal"
        rows.append(["known_breaks", name, kind, meaning, "", "CC0 1.0"])
    return rows


# --- writing ------------------------------------------------------------------------------


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def csv_bytes(table: pa.Table) -> bytes:
    """The rows as CSV text: a header of the column names (plain words, never quoted),
    booleans as 1 and 0, empty cells for no value, cells quoted only when they must be."""
    cols = [pc.cast(table[f.name], pa.int8()) if pa.types.is_boolean(f.type) else table[f.name]
            for f in table.schema]  # fmt: skip
    buf = io.BytesIO()
    buf.write((",".join(table.column_names) + "\n").encode("utf-8"))
    if table.num_rows:
        pacsv.write_csv(pa.table(dict(zip(table.column_names, cols, strict=True))), buf, WRITE)
    return buf.getvalue()


def gzip_bytes(data: bytes) -> bytes:
    """Gzip with a fixed level, no file name and no time: the same data gives the same bytes."""
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buf, compresslevel=GZIP_LEVEL,
                       mtime=0) as gz:  # fmt: skip
        gz.write(data)
    return buf.getvalue()


def parquet_bytes(table: pa.Table) -> bytes:
    buf = io.BytesIO()
    pq.write_table(table, buf, compression="zstd")
    return buf.getvalue()


def years_of(table: pa.Table) -> list[int]:
    if table.num_rows == 0:
        return []
    lo, hi = pc.min(table["date"]).as_py(), pc.max(table["date"]).as_py()
    return list(range(lo.year, hi.year + 1))


class Writer:
    """Writes a pack's files, carrying over from the previous pack each data file whose rows
    did not change, and collects their manifest entries."""

    def __init__(self, out: Path, previous: Path | None) -> None:
        self.out = out
        self.files: list[dict[str, Any]] = []
        self.carried = 0
        self.previous = previous
        self.prev: dict[str, dict[str, Any]] = {}
        if previous is not None:
            manifest = json.loads((previous / "manifest.json").read_text(encoding="utf-8"))
            self.prev = {f["path"]: f for f in manifest["files"]}

    def put(self, rel: str, data: Callable[[], bytes], content: bytes | None,
            table: str | None, rows: int | None) -> None:  # fmt: skip
        """Write ``rel``; ``content`` is the rows as CSV text (None for documents)."""
        path = self.out / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        key = hashlib.sha256(content).hexdigest() if content is not None else None
        before = self.prev.get(rel)
        old = self.previous / rel if self.previous is not None else None
        if (key is not None and before is not None and before.get("content_sha256") == key
                and old is not None and old.exists() and sha256(old) == before["sha256"]):  # fmt: skip
            shutil.copyfile(old, path)
            self.carried += 1
        else:
            path.write_bytes(data())
        entry = {"path": rel, "bytes": path.stat().st_size, "sha256": sha256(path),
                 "table": table, "rows": rows, "license": CC0 if table else None}  # fmt: skip
        if key is not None:
            entry["content_sha256"] = key
        self.files.append(entry)


class DraftAfterFinal(ValueError):
    """A draft card was asked for a version that follows one whose card is final."""


def card_is_final(pack: Path) -> bool:
    """The pack has a card and it carries no draft mark (the test :func:`card_problems` uses)."""
    card = pack / "README.md"
    return card.exists() and "DRAFT" not in card.read_text(encoding="utf-8")


def build(
    tables_dir: Path,
    out: Path,
    version: str,
    end: date,
    topic_set: str,
    facts: dict[str, Any],
    citation: Path,
    assets: Path,
    break_rows: list[dict[str, Any]],
    say: Say = print,
    previous: Path | None = None,
) -> dict[str, Any]:
    """Write the pack into ``out`` (which must not exist) and return its manifest.

    A version that follows a released one is a release too: when the ``previous`` pack's card
    is final, a draft card is refused (:class:`DraftAfterFinal`) before anything is written.
    """
    if out.exists():
        raise FileExistsError(f"{out} exists; a pack is built once. Move it aside first.")
    if previous is not None and facts.get("draft", True) and card_is_final(previous):
        raise DraftAfterFinal(
            f"the card of {previous.name} is final (no DRAFT), so {version} cannot carry a "
            "draft card: build it with --final. Nothing was written."
        )
    out.mkdir(parents=True)
    w = Writer(out, previous)
    rows: dict[str, int] = {}
    for name in SMALL_TABLES:
        t = pq.read_table(tables_dir / f"{name}.parquet")
        text = csv_bytes(t)
        w.put(f"data/{name}.parquet", lambda t=t: parquet_bytes(t), text, name, t.num_rows)
        w.put(f"csv/{name}.csv", lambda text=text: text, text, name, t.num_rows)
        rows[name] = t.num_rows
    for name in DAILY_TABLES:
        t = pq.read_table(tables_dir / f"{name}.parquet")
        rows[name] = t.num_rows
        if name != YEARLY_PARQUET:
            w.put(f"data/{name}.parquet", lambda t=t: parquet_bytes(t), csv_bytes(t), name,
                  t.num_rows)  # fmt: skip
        year = pc.year(t["date"])
        for y in years_of(t):
            part = t.filter(pc.equal(year, y))
            text = csv_bytes(part)
            if name == YEARLY_PARQUET:
                w.put(f"data/{name}_{y}.parquet", lambda p=part: parquet_bytes(p), text, name,
                      part.num_rows)  # fmt: skip
            w.put(f"csv/{name}/{name}-{y}.csv.gz", lambda text=text: gzip_bytes(text), text,
                  name, part.num_rows)  # fmt: skip
            say(f"pack: {name} {y}: {part.num_rows:,} rows")
        del t
    start = starthere.table(tables_dir, end)
    start_text = csv_bytes(start)
    w.put(START_CSV, lambda: start_text, start_text, "00_start_here", start.num_rows)
    facts = {**facts, **table_facts(tables_dir), "rows": rows, "version": version,
             "end": end.isoformat(), "topic_set": topic_set, "start_rows": start.num_rows,
             "breaks": breaks.summary(break_rows)}  # fmt: skip
    calendar = pq.read_table(tables_dir / "calendar.parquet")

    def workbook() -> bytes:
        tmp = out / (START_XLSX + ".part")
        starthere.write_workbook(tmp, start, readme_lines(facts), calendar, fields_rows(), end)
        data = tmp.read_bytes()
        tmp.unlink()
        return data

    w.put(START_XLSX, workbook, None, None, None)
    w.put(FIELDS_CSV, _fields_csv, None, None, None)
    breaks_text_ = breaks.csv_bytes(break_rows)
    w.put(BREAKS_CSV, lambda: breaks_text_, None, None, None)
    w.put("LICENSES.md", lambda: licenses_text().encode("utf-8"), None, None, None)
    cff = dataset_citation(citation.read_text(encoding="utf-8"), version)
    w.put("CITATION.cff", lambda: cff.encode("utf-8"), None, None, None)
    w.put(COVER, (assets / COVER).read_bytes, None, None, None)
    manifest = {
        "dataset": DATASET,
        "version": version,
        "built": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "code": {"package": "cancerpulse", "version": __version__},
        "span": {"start": "2015-07-01", "end": end.isoformat()},
        "country_span_start": "2023-02-06",
        "topic_set": topic_set,
        "country_release_threshold": COUNTRY_THRESHOLD,
        "csv_layout": "daily tables gzipped by year; topics, series and calendar plain",
        "previous_version": previous.name if previous is not None else None,
        "carried_over": w.carried,
        "corrections": corrections(version),
        "rows": rows,
        "files": sorted(w.files, key=lambda f: f["path"]),
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1, default=str) + "\n",
                                       encoding="utf-8")  # fmt: skip
    write_card(out, tables_dir, facts, break_rows)
    if previous is not None:
        say(f"carried over from {previous.name}: {w.carried} of {len(w.files)} files")
    return manifest


def write_card(
    pack: Path, tables_dir: Path, facts: dict[str, Any], break_rows: list[dict[str, Any]]
) -> str:
    """Write the pack's card (``README.md``) from its manifest, the tables and ``facts``; the
    manifest does not list the card, so a card can be rewritten without changing it."""
    m = json.loads((pack / "manifest.json").read_text(encoding="utf-8"))
    end = date.fromisoformat(m["span"]["end"])
    start_rows = next(f["rows"] for f in m["files"] if f["path"] == START_CSV)
    facts = {**facts, **table_facts(tables_dir), "rows": m["rows"], "version": m["version"],
             "end": end.isoformat(), "topic_set": m["topic_set"], "start_rows": start_rows,
             "breaks": breaks.summary(break_rows), "sizes": sizes(m["files"]),
             "last_month": f"{end:%B %Y}", "last_month_days": end.day}  # fmt: skip
    text = card_text(facts)
    (pack / "README.md").write_text(text, encoding="utf-8")
    return text


def dataset_citation(software: str, version: str) -> str:
    """The dataset's citation file, from the repository's (software) one: comments dropped, type
    dataset, the data's license, the version and the dataset's address."""
    lines = []
    for line in software.splitlines():
        if line.startswith("#") or line.startswith(("version:", "date-released:", "url:")):
            continue
        if line.startswith("type:"):
            line = "type: dataset"
        elif line.startswith("license:"):
            line = f"license: {CC0}"
        elif line.startswith("message:"):
            line = 'message: "If you use this dataset, please cite it as below."'
        lines.append(line)
        if line.startswith("title:"):
            lines.append(f'version: "{version}"')
            lines.append(f'url: "{HF_URL}"')
    return "\n".join(lines) + "\n"


def _fields_csv() -> bytes:
    buf = io.StringIO()
    wr = csv.writer(buf, lineterminator="\n")
    wr.writerow(["table", "column", "type", "meaning", "allowed_values", "license"])
    wr.writerows(fields_rows())
    return buf.getvalue().encode("utf-8")


def sizes(files: list[dict[str, Any]]) -> dict[str, int]:
    out: Counter[str] = Counter()
    for f in files:
        p = f["path"]
        kind = ("parquet" if p.endswith(".parquet") else "csv_gz" if p.endswith(".csv.gz")
                else "csv" if p.startswith("csv/") else "other")  # fmt: skip
        out[kind] += f["bytes"]
    return dict(out)


def table_facts(tables_dir: Path) -> dict[str, Any]:
    """What the card says that the tables themselves tell: counts only."""
    topics = pq.read_table(tables_dir / "topics.parquet")
    series = pq.read_table(tables_dir / "series.parquet")
    kinds = Counter(topics["kind"].to_pylist())
    order = ("cancer", "screening", "treatment", "prevention")
    words = {"cancer": "cancers", "screening": "screening tests", "treatment": "treatments",
             "prevention": "vaccines"}  # fmt: skip
    totals = pq.read_table(tables_dir / "totals_daily.parquet",
                           columns=["project", "views_automated"])  # fmt: skip
    auto = totals.filter(pc.is_valid(totals["views_automated"]))
    country = pq.read_table(tables_dir / "views_country_daily.parquet", columns=["views_dp"])
    return {
        "topics_released": topics.num_rows,
        "kinds": ", ".join(f"{kinds[k]:,} {words[k]}" for k in order if kinds.get(k)),
        "provenance": dict(Counter(topics["provenance"].to_pylist())),
        "series": series.num_rows,
        "wikipedias": len(set(series["project"].to_pylist())),
        "late": sum(series["late_start"].to_pylist()),
        "rename_check": dict(Counter(series["rename_check"].to_pylist())),
        "automated_wikipedias": len(set(auto["project"].to_pylist())),
        "core": sorted(
            language(p) for p in set(series.filter(series["core"])["project"].to_pylist())
        ),
        "rows_at_90": pc.sum(pc.equal(country["views_dp"], COUNTRY_THRESHOLD)).as_py() or 0,
        "steps_on_time": _steps_words(*tables.steps_on_time(tables_dir)),
    }


def _steps_words(found: int, of: int) -> str:
    return (f"{found:,} of the {of:,} core series that start on time step up eight times or more "
            "within two months; some of them may be such renames.")  # fmt: skip


# --- texts --------------------------------------------------------------------------------

LANGUAGES = {
    "ar": "Arabic", "ca": "Catalan", "de": "German", "en": "English", "es": "Spanish",
    "fa": "Persian", "fi": "Finnish", "fr": "French", "he": "Hebrew", "hy": "Armenian",
    "id": "Indonesian", "it": "Italian", "ja": "Japanese", "ko": "Korean", "nl": "Dutch",
    "pl": "Polish", "pt": "Portuguese", "ru": "Russian", "sr": "Serbian", "tr": "Turkish",
    "uk": "Ukrainian", "vi": "Vietnamese", "zh": "Chinese",
}  # fmt: skip


def language(project: str) -> str:
    code = project.removesuffix(".wikipedia")
    return LANGUAGES.get(code, code)


def readme_lines(f: dict[str, Any]) -> list[str]:
    return [
        f"CancerPulse {f['version']}: daily attention to cancer topics on Wikipedia",
        "",
        f"{NOT_MEDICAL}. These files count how often Wikipedia articles about cancers, screening",
        "tests, treatments and vaccines were read. They say nothing about anyone's health, and",
        "they hold no data about readers and no people.",
        "",
        "Start here (sheet 'Start here'): one row per topic and month from July 2015, with the",
        "views of its English Wikipedia article, the views of its articles in every Wikipedia",
        "together, and English Wikipedia's total views that month. An empty cell means no",
        "series row that month, never 0. The last month is partial (the 'days' column gives",
        "each month's days), so its low total is not a drop. 'Columns' explains each column.",
        "",
        f"Span: 2015-07-01 to {f['end']} (language series); 2023-02-06 on (country table).",
        f"Topic set {f['topic_set']}: {f['topics_released']} topics released "
        f"({f['kinds']}), {f['series']:,} article series in {f['wikipedias']} Wikipedias.",
        "",
        "The daily tables (in Parquet and gzipped CSV files on the dataset's page) have up to",
        "2 million rows a year, more than a spreadsheet holds: read them with R, Python or a",
        "database.",
        "",
        "The country table: Wikimedia's differentially private counts, used as published. A",
        "page appears for a country only when its noisy count passed the release threshold:",
        "90 views for lower-risk countries (550 or 1,000 for medium and higher-risk ones).",
        f"{THRESHOLD_AS_FOUND}. A missing row is not a zero. Most topics never pass it.",
        "",
        "Other sheets: the calendar (US awareness months, USPSTF recommendations, FDA",
        "approvals) and the fields of every table.",
        "",
        "License: CC0 1.0 for the data (see LICENSES.md).",
    ]


def licenses_text() -> str:
    return """# Licenses

## The data: CC0 1.0

Every data file in this pack (`data/`, `csv/`, `00_start_here.csv`, `00_start_here.xlsx`,
`fields.csv`, `known_breaks.csv`) is dedicated to the public domain under
[CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/). The sources allow it:

| Table | Source | The source's terms |
|---|---|---|
| `views_language_daily`, `totals_daily`, `series` | Wikimedia Analytics API (page views) | "Data provided by the API is available under the CC0 1.0 license" ([access policy](https://doc.wikimedia.org/generated-data-platform/aqs/analytics-api/documentation/access-policy.html)) |
| `views_country_daily` | Wikimedia's differentially private `country_project_page` files | "All Analytics datasets are available under the Creative Commons Zero (CC0) public domain dedication, unless otherwise specified." ([dumps license page](https://dumps.wikimedia.org/legal.html)) |
| `topics` | Wikidata | "All structured data (i.e. the main, Property, Lexeme, and EntitySchema namespaces) is released into the public domain under Creative Commons Zero." ([Wikidata:Licensing](https://www.wikidata.org/wiki/Wikidata:Licensing)) |
| `calendar` | US Federal Register and GovInfo (presidential proclamations), the USPSTF, the FDA | Dates, names and links only, from US federal pages; no text of these pages is copied beyond names. |

Article titles are names of Wikipedia articles; no article text is included.

The cover (`cancerpulse_cover.png`) is drawn from these tables; its type is Inter (SIL Open Font
License 1.1).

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


def _n(x: float) -> str:
    return f"{x:.2f}"


def breaks_text(f: dict[str, Any]) -> str:
    """The card's words on the known breaks, from the measured steps."""
    s = f["breaks"]
    sums = f.get("break_sums", {})
    lines = []
    for day in ("2026-06-20", "2026-10-26", "2025-03-15"):
        x = s[day]
        low = ", ".join(f"{language(p)} {_n(v)}" for p, v in x["lowest"][:5] if v < 0.95)
        lines.append(f"at {day} the median step is {x['median']:.3f} and {x['below']} of "
                     f"{x['wikipedias']} fall below 0.95" + (f" ({low})" if low else ""))  # fmt: skip
    t = s["2026-06-20"]["topics"]
    sum_words = ", ".join(f"{sums[d]:.3f} at {d}" for d in ("2025-03-15", "2026-06-20",
                                                              "2026-10-26") if d in sums)  # fmt: skip
    return (
        "The sum of the 23 core Wikipedias moves little"
        + (f" (net of season, {sum_words})" if sum_words else "")
        + ", but single Wikipedias do not. Net of season, "
        + "; ".join(lines)
        + ". The topic series step by other amounts than the totals (Catalan "
        + f"{_n(t.get('ca.wikipedia', 0))}, Persian {_n(t.get('fa.wikipedia', 0))} at "
        + "2026-06-20), so a topic's share of its Wikipedia steps too."
    )


#: Corrections of values that a released version held: the version that carries the correction,
#: and one sentence for the data card (it stays in every later card) and for that version's
#: pull request. Counts only.
CORRECTIONS: tuple[tuple[str, str], ...] = (
    (
        "0.1.1",
        "Version 0.1.1 corrects three series (in two Wikipedias): version 0.1.0 had added the "
        "views of one old title twice to each, because the article had been moved into its "
        "present title twice. Their daily views from 2015 on and their `series.total_views` "
        "are lower than in 0.1.0, by 8%, 20% and 36% of those totals; no other series and no "
        "other row changed.",
    ),
)


def version_numbers(version: str) -> tuple[int, int, int]:
    """MAJOR, MINOR, PATCH at the start of a version's name (a trial build's name goes on)."""
    m = re.match(r"(\d+)\.(\d+)\.(\d+)", version)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else (0, 0, 0)


def corrections(version: str, earlier: bool = False) -> list[str]:
    """The corrections ``version`` carries; with ``earlier``, those of earlier versions too
    (what a card names: a reader of any later version should know what an old one held)."""
    here = version_numbers(version)
    return [
        text for made, text in CORRECTIONS
        if version_numbers(made) == here or (earlier and version_numbers(made) < here)
    ]  # fmt: skip


def card_text(f: dict[str, Any]) -> str:
    rows, sz = f["rows"], f["sizes"]
    corrected = corrections(f["version"], earlier=True)
    corrections_note = f"\n**Corrections.** {' '.join(corrected)}\n" if corrected else ""
    draft = f.get("draft", True)
    configs = "\n".join(
        f'  - config_name: {t}\n    data_files: "data/{t}{"_*" if t == YEARLY_PARQUET else ""}'
        f'.parquet"' + ("\n    default: true" if t == "topics" else "")
        for t in TABLES
    )
    rc = f["rename_check"]
    checked = sum(rc.get(k, 0) for k in ("renamed", "no_rename_found", "new_page"))
    unchecked = rc.get("not_checked", 0)
    left = f["left_out"]
    without = "; ".join(f"{q} ({why})" for q, why in f["topics_without_series"])
    gaps = f["gaps"]
    gap_words = (
        f"No row on {gaps[0][1]} for {len(gaps)} small Wikipedias "
        f"({', '.join(p.removesuffix('.wikipedia') for p, _ in gaps)}): the API lists no total "
        "for that day (asked again on 2026-12-05, it answered 404), so those days have no "
        "denominator."
        if gaps
        else "Every day of every series has its Wikipedia's total."
    )
    cal = f["calendar"]
    marker = f" (DRAFT, {f['version']})" if draft else f" {f['version']}"
    draft_note = (
        "\n**DRAFT: not released.** This card is checked locally and on a private page; nothing "
        "is public until the maintainer approves the release.\n"
        if draft
        else ""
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
  - time-series
size_categories:
  - 10M<n<100M
configs:
{configs}
---

# CancerPulse{marker}

![CancerPulse: daily English Wikipedia views of the most-read cancer articles](cancerpulse_cover.png)

**{NOT_MEDICAL}.** CancerPulse counts how often Wikipedia articles about cancers, screening
tests, treatments and vaccines were read, each day and in each language, from 2015-07-01 to
{f["end"]}. It measures attention to pages, not health: it says nothing about illness, risk,
screening or treatment, holds no data about readers, and collects no people.
{draft_note}
## Start here

- **`00_start_here.csv`**: one row per topic and month ({f["start_rows"]:,} rows), with the
  views of the topic's English Wikipedia article, the views of its articles in every Wikipedia
  together, and English Wikipedia's total views that month beside them. It opens in Excel or
  any spreadsheet and is made for charting a topic over time.
- **`00_start_here.xlsx`**: the same rows, with a sheet that explains each column, the calendar
  and the fields of every table.
- **The last month is partial**: {f["last_month"]} holds {f["last_month_days"]} days (the `days`
  column gives each month's days), so its low total is not a drop.
- **`fields.csv`** explains every column of every file; **`known_breaks.csv`** lists the days
  Wikimedia changed its bot detection, with the step in each of the {len(f["core"])} core
  Wikipedias, those with articles on 100 or more topics (`series.core`): {", ".join(f["core"])}.
- The daily tables hold up to 2 million rows a year, more than a spreadsheet's 1,048,576:
  read them with R, Python or a database. In Python:

```python
from datasets import load_dataset
topics = load_dataset("{DATASET}", "topics", split="train")
views = load_dataset("{DATASET}", "views_language_daily", split="train")
```

or `pandas.read_parquet("hf://datasets/{DATASET}/data/topics.parquet")`; in R,
`arrow::read_parquet()` on a downloaded file.

## What is in it

| Table | Rows | What a row is |
|---|---|---|
| `topics` | {rows["topics"]:,} | a Wikidata item: {f["kinds"]} |
| `series` | {rows["series"]:,} | an article on a topic in one Wikipedia ({
        f["wikipedias"]
    } Wikipedias) |
| `views_language_daily` | {
        rows["views_language_daily"]:,} | views of a series on a day (exact; agent `user`) |
| `totals_daily` | {
        rows[
            "totals_daily"
        ]:,} | all views of a Wikipedia on a day (the denominator); `automated` views too for the {
        f["automated_wikipedias"]
    } core Wikipedias |
| `views_country_daily` | {
        rows[
            "views_country_daily"
        ]:,} | a series, a country and a day where Wikimedia's noisy count passed the **90-view** threshold (thin) |
| `calendar` | {
        rows[
            "calendar"
        ]:,} | a dated US event: awareness month, USPSTF final recommendation, FDA approval |

Files: Parquet in `data/` ({_mb(sz.get("parquet", 0))}; `views_language_daily` one file a
year), the main format, which the configurations above read. CSV copies in `csv/`: the three
daily tables gzipped, one file a year (`csv/<table>/<table>-<year>.csv.gz`,
{_mb(sz.get("csv_gz", 0))}), and `topics`, `series` and `calendar` plain
({_mb(sz.get("csv", 0))}). `manifest.json` lists every file with its rows, size and SHA-256.

## How it was made

- **Topics** (set {f["topic_set"]}): {f["frozen"]} topics were frozen after the maintainer's
  review ({f["review"]}); **{f["topics_released"]} are released**. Cancers are the items with a
  malignant-neoplasm code (ICD-10 chapter C, ICD-10-CM C, ICD-11 2A to 2D) and at least one
  Wikipedia article; screening tests, treatments and two vaccines come from a reviewed seed
  list. Topics with series in fewer than 5 Wikipedias are kept and flagged. Named drugs wait for
  a later version.
- **Provenance:** {f["provenance"].get("rule_selected", 0):,} topics are `rule_selected`:
  {RULE_SELECTED}. {f["provenance"].get("llm_drafted_human_validated", 0):,} are
  `llm_drafted_human_validated`: {SEED_DRAFTED}; the rows hold Wikidata's facts, and no text a
  model wrote ships ({REPO_URL}/blob/main/docs/licenses.md).
- **Series left out:** {left["not_articles"]} series whose Wikidata sitelink led to a redirect
  ({left["redirect"]}) or to no page ({left["missing"]}) when checked on 2026-12-04, as redirect
  views are not added; and {left["not_language_editions"]} series in Abstract Wikipedia, which
  renders its pages from Wikidata and is not a language edition. Topics left without a series:
  {without or "none"}.
- **Language series:** the Wikimedia Analytics API, per article, daily, all access, agent
  `user`, from 2015-07-01. A series starts on its first day with views; inside it, a day the
  API did not list is 0.
- **Renamed articles:** of the series whose views start after 2015-07-31, the
  {checked:,} in the 23 core Wikipedias were checked in the move log: {rc.get("renamed", 0):,}
  were renamed (their old titles' views are joined), {rc.get("no_rename_found", 0):,} show no
  rename and {rc.get("new_page", 0):,} are new pages. The other Wikipedias' {unchecked:,}
  late series were not checked (`series.rename_check`).
- **Totals:** each Wikipedia's daily views (agent `user`), to read a topic's share; for the 23
  core Wikipedias also the views the API classes as `automated` (from 2020-04-29).
- **Country table:** Wikimedia's differentially private `country_project_page` files from
  2023-02-06, used as published. A row exists only when the noisy count passed the release
  threshold: **90 views** for lower-risk countries (550 or 1,000 for medium and higher-risk
  ones). {THRESHOLD_AS_FOUND} ({f["rows_at_90"]:,} rows are exactly 90), and the table keeps
  them as published. **A missing row is not a zero**; noise is never removed and nothing is
  filled in. {f["country"]}
- **Calendar** (read on {cal["read"]}): {cal["text"]} Every row is `rule_selected`:
  {CALENDAR_RULE}.

## Known breaks

Wikimedia changed how it tells people from automated traffic at three points, and daily human
views step down at them. **2025-03-15** stands for mid-March 2025 (Wikimedia gives no exact
day); **2026-06-20** is the first day of Wikimedia's re-processing of past days with its new
bot detection, KAPOW; **2026-10-26** is KAPOW's deployment. {breaks_text(f)}

**Do not compare a language across these dates without allowing for them**, for example
against the same days a year earlier. `known_breaks.csv` gives, for each date and core
Wikipedia, what changed with Wikimedia's sources, the step in the Wikipedia's totals and the
step in this dataset's articles, raw and net of season.

## What an absent row means

- **`views_language_daily`:** inside a series (from `series.first_day` to `series.last_day`)
  every day has a row, and 0 is a day the API listed no views. Before its first day there is
  no row: the API listed no views for that title then. Every series with views runs to the
  span's last day ({f["end"]}): when an article's views stop earlier (the page was moved,
  merged or deleted, or nobody read it), the days after its last views are 0, because the API
  listed none, and there is no row after `series.last_day`. The series' first day and
  `rename_check` tell whether the page existed under that title.
- **`totals_daily`:** one row per Wikipedia and day. {gap_words} `views_automated` is empty
  outside the core Wikipedias and before 2020-04-29.
- **`views_country_daily`:** a missing row means the day was below the threshold or had no
  file (2026-11-08 was empty when published; days after the newest file read): never a zero.
- **`00_start_here.csv`:** an empty cell means no series row that month, never 0.
- **`calendar`:** an event that is not listed may still have happened (see above).

## Read with care

- **Attention to pages, not health.** Page views follow search engines, apps, news and bots.
- **Redirects are not added.** Readers who arrive through another title (a redirect) are not
  counted in a series; the pilot measured 1.3% of English views for breast cancer and 2.1% for
  lung cancer.
- **Renames were checked only for series that start late** (after 2015-07-31). An article
  renamed later in the span, whose present title already had a few readers before the move, is
  not checked, and its earlier readers under the old title are not joined. {
        f.get("steps_on_time", "")
    }
- **Languages are not countries**, and the country counts are noisy, thresholded and count
  unique views per device; never add or subtract them from the language counts. From
  2026-07-24 a few English items appear under two page ids on the same day (`page_id`); both
  rows are kept as published and must not be added.
- **The calendar is US-centred** (its open primary sources are US agencies) and incomplete.

## Updates

New days are added each week as a patch version (0.1.1, 0.1.2, …), proposed as a pull request
on this page and published when the maintainer merges it; only files whose rows changed are
replaced. Minor versions (0.2.0, …) are tagged and archived with the code.
{corrections_note}
## Licenses

Data: CC0 1.0. Code: Apache-2.0 ({REPO_URL}). See `LICENSES.md`.

## Citation

{f["citation"].format(version=f["version"])}

The code and documents that build the dataset (no page-view table) are archived on Zenodo:
https://doi.org/{ZENODO_CONCEPT_DOI} (all versions).

Wikipedia and Wikimedia are trademarks of the Wikimedia Foundation. CancerPulse is an
independent project and is not endorsed by or affiliated with the Wikimedia Foundation.
"""


# --- the Kaggle folder --------------------------------------------------------------------

#: The Kaggle page is public (Kaggle cannot make a public dataset private again), and every
#: settings update sends the visibility: the folder says what the live page is.
KAGGLE_PRIVATE = False
#: Since 2026-12-05: no cover file in the folder and no "image" key in its metadata. A metadata
#: update would send the cover cropped at fixed pixels (560 by 280 from the top left); the cover
#: stays as it was set by hand on the website.
KAGGLE_COVER_NAMES = tuple(
    f"dataset-cover-image{ext}" for ext in (".png", ".jpg", ".jpeg", ".webp")
)
KAGGLE_METADATA = "dataset-metadata.json"
#: The Kaggle page's update frequency: a new Kaggle version with each minor version, about
#: monthly (the weekly patch versions are on Hugging Face only).
KAGGLE_UPDATE_FREQUENCY = "monthly"
#: The page's sources (Kaggle's "Provenance: Sources"), one line per item.
KAGGLE_SOURCES = """\
- Page views by language (views_language_daily, totals_daily, series): the Wikimedia Analytics
  API (https://doc.wikimedia.org/generated-data-platform/aqs/analytics-api/), daily, all access,
  agent user, from 2015-07-01 to $end. CC0 1.0.
- Page views by country (views_country_daily): Wikimedia's differentially private
  country_project_page files, from 2023-02-06, used as published
  (https://meta.wikimedia.org/wiki/Differential_privacy). CC0 1.0.
- Topics (topics): Wikidata (https://www.wikidata.org). CC0 1.0.
- Calendar (calendar): US presidential proclamations (Federal Register and GovInfo), USPSTF
  final recommendations and FDA oncology approval notices, read on $calendar_read; dates, names
  and links only.
"""
#: The page's file descriptions (the words the maintainer's page uses), with every count and
#: date filled from the pack; ``$partial`` and ``$gap_sentence`` may be empty.
KAGGLE_FILE_TEXTS: tuple[tuple[str, str], ...] = (
    (START_CSV, "Start here. One row per topic and month ($start_rows rows): the views of the "
     "topic's English Wikipedia article, the views of its articles in every Wikipedia together, "
     "and English Wikipedia's total views that month. It opens in Excel or any spreadsheet."
     "$partial An empty cell means no series row that month, never 0."),
    (START_XLSX, "The start-here rows as an Excel workbook, for people who work in a "
     "spreadsheet. Sheets: Read me, Start here (the same $start_rows rows as 00_start_here.csv), "
     "Columns (what each start-here column means), Calendar (the dated US events) and Fields "
     "(every column of every table)."),
    ("calendar.csv", "$rows_calendar dated US events: $awareness awareness months (from "
     "presidential proclamations), $guidelines USPSTF final recommendations on cancer and "
     "$approvals FDA oncology approval notices, each with its source; dates, names and links "
     "only. The calendar is US-centred and incomplete: an event that is not listed may still "
     "have happened."),
    (FIELDS_CSV, "Every column of every file in this dataset: its table, type, meaning, allowed "
     "values and license. Read it beside any table."),
    (BREAKS_CSV, "The days Wikimedia changed how it tells people from automated traffic "
     "($break_dates), with Wikimedia's sources and, for each of the $core core Wikipedias, the "
     "step in the Wikipedia's total views and in this dataset's articles, raw and net of season. "
     "Do not compare a language across these dates without allowing for them."),
    ("series.csv", "One row per article on a topic in one Wikipedia: $rows_series series in "
     "$wikipedias Wikipedias, with the title whose views were read, its first and last day, its "
     "total views and what the rename check found."),
    ("topics.csv", "One row per Wikidata item followed: $rows_topics topics ($kinds), with their "
     "ICD codes, the rule that chose each one and its provenance."),
    ("totals_daily.csv", "All views of a Wikipedia on a day by people (agent user), the "
     "denominator for a topic's share ($rows_totals_daily rows); for the $core core Wikipedias "
     "also the views the API classes as automated, from $automated_from.$gap_sentence"),
    ("views_country_daily.csv", "Wikimedia's differentially private count for a series, a "
     "country and a day, as published, from $country_from ($rows_views_country_daily rows). A row "
     "exists only where the noisy count passed the release threshold (90 views for lower-risk "
     "countries), so a missing row is not a zero. Languages are not countries: never add these "
     "counts to, or subtract them from, the language counts."),
    ("views_language_daily.csv", "Views of a series on a day by people (agent user, all "
     "access), exact, from $start to $end ($rows_views_language_daily rows). Inside a series "
     "every day has a row, and 0 is a day the API listed no views; before a series' first day "
     "there is no row. Wikimedia's bot detection changed on $break_dates: see known_breaks.csv."),
)  # fmt: skip
#: The columns of fields.csv itself.
FIELDS_COLUMNS = (
    ("table", "The table or file the column belongs to."),
    ("column", "The column's name."),
    ("type", "The column's type: string, integer, decimal, boolean or date."),
    ("meaning", "What the column holds."),
    ("allowed_values", "The values the column may take."),
    ("license", "The column's license."),
)
_KIND_WORDS = (("cancer", "cancers"), ("screening", "screening tests"),
               ("treatment", "treatments"), ("prevention", "vaccines"))  # fmt: skip


def _and(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def kaggle_values(
    pack: Path, manifest: dict[str, Any], gaps: list[tuple[str, str]] | None = None
) -> dict[str, str]:
    """Every count and date the Kaggle texts use, from the manifest and the pack's tables, and
    ``gaps`` ((project, day) where the totals list no row, from ``data/known_gaps.csv``)."""
    start = date.fromisoformat(manifest["span"]["start"])
    end = date.fromisoformat(manifest["span"]["end"])
    start_rows = next(f["rows"] for f in manifest["files"] if f["path"] == START_CSV)
    data = pack / "data"
    topics = Counter(pq.read_table(data / "topics.parquet", columns=["kind"])["kind"].to_pylist())
    series = pq.read_table(data / "series.parquet", columns=["project", "core"])
    calendar = pq.read_table(data / "calendar.parquet", columns=["kind", "retrieved"])
    kinds = Counter(calendar["kind"].to_pylist())
    totals = pq.read_table(data / "totals_daily.parquet", columns=["date", "views_automated"])
    auto = totals.filter(pc.is_valid(totals["views_automated"]))
    last_day = (date(end.year + (end.month == 12), end.month % 12 + 1, 1) - end).days == 1
    partial = (
        "" if last_day else f" The last month is partial: {end:%B %Y} holds {end.day} days (see "
        "days), so its low total is not a drop."
    )  # fmt: skip
    gap_days = sorted({d for _, d in gaps or []})
    if not gap_days:
        gap_sentence = ""
    elif len(gap_days) == 1:
        gap_sentence = (f" No row on {gap_days[0]} for {len(gaps or [])} small Wikipedias, which "
                        "the API lists no total for.")  # fmt: skip
    else:
        gap_sentence = (f" No row on {len(gaps or [])} days of small Wikipedias, which the API "
                        "lists no total for (see the data card).")  # fmt: skip
    return {
        "version": manifest["version"], "start": start.isoformat(), "end": end.isoformat(),
        "hf_url": HF_URL, "last_month": f"{end:%B %Y}", "last_month_days": str(end.day),
        "start_rows": f"{start_rows:,}", "partial": partial, "gap_sentence": gap_sentence,
        "calendar_read": (pc.max(calendar["retrieved"]).as_py() or end).isoformat()
        if calendar.num_rows else end.isoformat(),
        "awareness": f"{kinds.get('awareness_month', 0):,}",
        "guidelines": f"{kinds.get('guideline', 0):,}", "approvals": f"{kinds.get('approval', 0):,}",
        "kinds": ", ".join(f"{topics[k]:,} {w}" for k, w in _KIND_WORDS if topics.get(k)),
        "wikipedias": f"{len(set(series['project'].to_pylist())):,}",
        "core": f"{len(set(series.filter(series['core'])['project'].to_pylist())):,}",
        "automated_from": pc.min(auto["date"]).as_py().isoformat() if auto.num_rows else "",
        "country_from": manifest.get("country_span_start", ""),
        "break_dates": _and(sorted(breaks.DATES)),
        **{f"rows_{k}": f"{v:,}" for k, v in manifest["rows"].items()},
    }  # fmt: skip


def kaggle(
    pack: Path,
    out: Path,
    owner: str,
    description: str,
    gaps: list[tuple[str, str]] | None = None,
) -> list[str]:
    """The Kaggle folder: one plain CSV per table (the yearly files joined, the header once),
    the start-here files, the field list, the known breaks and the page's metadata (no cover).
    Returns the files written."""
    if out.exists():
        raise FileExistsError(f"{out} exists; move it aside first.")
    out.mkdir(parents=True)
    manifest = json.loads((pack / "manifest.json").read_text(encoding="utf-8"))
    for name in (START_CSV, START_XLSX, FIELDS_CSV, BREAKS_CSV):
        shutil.copyfile(pack / name, out / name)
    for name in SMALL_TABLES:
        shutil.copyfile(pack / "csv" / f"{name}.csv", out / f"{name}.csv")
    for name in DAILY_TABLES:
        parts = sorted(f["path"] for f in manifest["files"]
                       if f["path"].startswith(f"csv/{name}/"))  # fmt: skip
        with (out / f"{name}.csv").open("wb") as dst:
            for i, rel in enumerate(parts):
                with gzip.open(pack / rel, "rb") as src:
                    header = src.readline()
                    if i == 0:
                        dst.write(header)
                    shutil.copyfileobj(src, dst, 1 << 20)
    values = kaggle_values(pack, manifest, gaps)
    (out / KAGGLE_METADATA).write_text(
        json.dumps(kaggle_metadata(owner, description, values), indent=2) + "\n", "utf-8"
    )
    return sorted(p.name for p in out.iterdir())


def kaggle_metadata(owner: str, description: str, values: dict[str, str]) -> dict[str, Any]:
    """The page's settings, as a metadata update would send them (every one, no cover)."""
    columns = kaggle_columns()
    return {
        "title": "CancerPulse: Wikipedia Attention to Cancer",
        "id": f"{owner}/cancerpulse",
        "subtitle": "Daily Wikipedia views of cancer, screening and treatment articles",
        "description": kaggle_text(string.Template(description).substitute(values)),
        "isPrivate": KAGGLE_PRIVATE,
        "licenses": [{"name": "CC0-1.0"}],
        "keywords": ["health", "cancer", "internet", "time series analysis", "tabular"],
        "userSpecifiedSources": kaggle_text(
            string.Template(KAGGLE_SOURCES).substitute(values)
        ).rstrip("\n"),
        "expectedUpdateFrequency": KAGGLE_UPDATE_FREQUENCY,
        "resources": [
            {
                "path": n,
                "description": d,
                **({"schema": {"fields": columns[n]}} if n in columns else {}),
            }
            for n, d in kaggle_files(values)
        ],
    }


def kaggle_columns() -> dict[str, list[dict[str, str]]]:
    """Each CSV file's columns for the Kaggle page, with their meanings from fields.csv, in the
    order of the file's header. No type: Kaggle detects types itself, and a declared one can
    disagree with the page (it shows month as a date; the flags hold 1 and 0)."""
    out: dict[str, list[dict[str, str]]] = {}
    for table, column, _type, meaning, _allowed, _license in fields_rows():
        out.setdefault(f"{table}.csv", []).append({"name": column, "description": meaning})
    out[FIELDS_CSV] = [{"name": n, "description": m} for n, m in FIELDS_COLUMNS]
    return out


def kaggle_text(md: str) -> str:
    """Markdown for Kaggle, which shows a single newline as a line break: each paragraph and
    each list item on one line; headings, table rows and code blocks as they are."""
    out: list[str] = []
    block: list[str] = []
    code = False

    def flush() -> None:
        if block:
            out.append(" ".join(block))
            block.clear()

    for raw in md.splitlines():
        line = raw.rstrip()
        if line.startswith("```"):
            flush()
            out.append(line)
            code = not code
        elif code:
            out.append(raw)
        elif not line.strip():
            flush()
            out.append("")
        elif line.startswith(("#", "|")):
            flush()
            out.append(line)
        elif re.match(r"^\s*([-*]|\d+\.)\s", line):
            flush()
            block.append(line)
        else:
            block.append(line.strip())
    flush()
    return "\n".join(out).strip() + "\n"


def kaggle_files(values: dict[str, str]) -> list[tuple[str, str]]:
    """The page's files in the folder's order, each with its description filled in."""
    return [(n, string.Template(t).substitute(values)) for n, t in KAGGLE_FILE_TEXTS]


def kaggle_check(folder: Path, pack: Path) -> list[str]:
    problems = []
    manifest = json.loads((pack / "manifest.json").read_text(encoding="utf-8"))
    names = sorted(p.name for p in folder.iterdir())
    want = {n for n, _ in KAGGLE_FILE_TEXTS} | {KAGGLE_METADATA}
    if set(names) - set(KAGGLE_COVER_NAMES) != want:
        problems.append(f"Kaggle folder: files {sorted((set(names) ^ want) - set(KAGGLE_COVER_NAMES))} "
                        "differ from the list")  # fmt: skip
    if any(n.endswith(".gz") for n in names):
        problems.append("Kaggle folder: a gzipped file (Kaggle unpacks it on upload)")
    data_names = [n for n in names if n.endswith((".csv", ".xlsx"))]
    if data_names and data_names[0] != START_CSV:
        problems.append("Kaggle folder: the start-here file is not first")
    if set(names) & set(KAGGLE_COVER_NAMES):
        problems.append("Kaggle folder: a cover image (a metadata update would send it cropped; "
                        "the cover is set by hand on the website)")  # fmt: skip
    meta_path = folder / KAGGLE_METADATA
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    meta = meta.get("info") or meta
    if "image" in meta:
        problems.append("Kaggle folder: an 'image' key in the metadata")
    if meta.get("isPrivate") is not KAGGLE_PRIVATE:
        problems.append(f"Kaggle folder: isPrivate is not {KAGGLE_PRIVATE} (the live page)")
    for name in TABLES:
        path = folder / f"{name}.csv"
        if path.exists():
            n = _lines(path)
            if n != manifest["rows"][name]:
                problems.append(f"Kaggle folder: {name}.csv has {n} rows, expected "
                                f"{manifest['rows'][name]}")  # fmt: skip
    return problems


# --- the check ----------------------------------------------------------------------------


def png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()[:24]
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise ValueError(f"{path} is not a PNG file")
    return struct.unpack(">II", data[16:24])


def _lines(path: Path) -> int:
    """Data lines of a CSV file, gzipped or plain (quoted cells hold no line breaks here)."""
    opener: Any = gzip.open if path.name.endswith(".gz") else open
    with opener(path, "rb") as fh:
        return sum(1 for _ in fh) - 1


def card_problems(card: str, final: bool) -> list[str]:
    problems = []
    if final == ("DRAFT" in card):
        problems.append("README.md: " + ("still marked DRAFT" if final else "not marked DRAFT"))
    if NOT_MEDICAL not in card.split("\n## ")[0]:
        problems.append("README.md: 'Not medical advice' is not at the top")
    if "license: cc0-1.0" not in card:
        problems.append("README.md: the license is not cc0-1.0")
    if ("**90-view**" not in card or "**90 views**" not in card or "not a zero" not in card
            or "90 or more" not in card or "more than 90" not in card):  # fmt: skip
        problems.append("README.md: the 90-view threshold, as published and as found, or 'a "
                        "missing row is not a zero' is not stated")  # fmt: skip
    if "collects no people" not in card:
        problems.append("README.md: does not say that no people are collected")
    if "R, Python or a database" not in card:
        problems.append("README.md: does not say how to read the daily tables")
    if "`rule_selected`" not in card:
        problems.append("README.md: the rule_selected label is not defined")
    headings = re.findall(r"^## (.+)$", card, flags=re.M)
    if [h for h in headings if h in CARD_HEADINGS] != list(CARD_HEADINGS):
        problems.append(f"README.md: the headings are not {', '.join(CARD_HEADINGS)} in order")
    if "default: true" not in card:
        problems.append("README.md: no default configuration")
    return problems


def check(
    pack: Path, raw: Path | None = None, assets: Path | None = None, final: bool = False
) -> list[str]:
    """Every rule of the release, on a built pack (and, given ``raw``, its raw file names;
    given ``assets``, the cover against the tracked file). ``final``: the card for release
    (no DRAFT)."""
    problems: list[str] = []
    manifest_path = pack / "manifest.json"
    if not manifest_path.exists():
        return ["manifest.json is missing"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    listed = {f["path"]: f for f in manifest["files"]}
    present = {p.relative_to(pack).as_posix() for p in pack.rglob("*") if p.is_file()}
    for rel in sorted(present - set(listed) - set(UNLISTED)):
        problems.append(f"{rel}: not in the manifest")
    for rel in UNLISTED:
        if rel not in present:
            problems.append(f"{rel}: missing")
    for rel in DOCUMENTS:
        if rel not in listed:
            problems.append(f"{rel}: not in the pack")
    for rel, f in listed.items():
        p = pack / rel
        if not p.exists():
            problems.append(f"{rel}: in the manifest but missing")
            continue
        if p.stat().st_size != f["bytes"] or sha256(p) != f["sha256"]:
            problems.append(f"{rel}: size or SHA-256 differs from the manifest")
        if rel not in DOCUMENTS and not NAME_RE.match(rel):
            problems.append(f"{rel}: a file name that is not a table name (names carry ids)")
        if PEOPLE.search(rel):
            problems.append(f"{rel}: a file about people")
    # tables: rows, people, the country rules
    by_table: dict[str, int] = {}
    for rel, f in listed.items():
        if not (pack / rel).exists():
            continue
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
        elif rel.startswith("csv/") or rel == START_CSV:
            n = _lines(pack / rel)
            if n != f["rows"]:
                problems.append(f"{rel}: {n} CSV lines, the manifest says {f['rows']}")
    for table, n in manifest.get("rows", {}).items():
        if by_table.get(table) != n:
            problems.append(f"{table}: {by_table.get(table)} rows in Parquet, expected {n}")
        in_csv = sum(f["rows"] for r, f in listed.items()
                     if f["table"] == table and r.startswith("csv/"))  # fmt: skip
        if in_csv != n:
            problems.append(f"{table}: {in_csv} rows in its CSV files, expected {n}")
    if set(manifest.get("rows", {})) != set(TABLES):
        problems.append("the pack's tables are not exactly the release tables")
    start = listed.get(START_CSV)
    if start and start["rows"] + 1 > EXCEL_ROWS:
        problems.append(f"{START_CSV}: more rows than a spreadsheet holds")
    # texts
    card = (pack / "README.md").read_text(encoding="utf-8") if (pack / "README.md").exists() else ""
    problems += card_problems(card, final)
    lic = (pack / "LICENSES.md").read_text("utf-8") if (pack / "LICENSES.md").exists() else ""
    if "CC0 1.0" not in lic or "Apache License, Version 2.0" not in lic:
        problems.append("LICENSES.md: CC0 1.0 for the data and Apache-2.0 for the code")
    fields = (pack / FIELDS_CSV).read_text("utf-8") if (pack / FIELDS_CSV).exists() else ""
    if "release threshold (90 views" not in fields or "90 or more" not in fields:
        problems.append("fields.csv: the country threshold is not stated as published and found")
    if "rule_selected (" not in fields:
        problems.append("fields.csv: the rule_selected label is not defined")
    if any(f"00_start_here,{name}," not in fields for name, *_ in starthere.COLUMNS):
        problems.append("fields.csv: a start-here column is not explained")
    brk = pack / BREAKS_CSV
    if brk.exists():
        with brk.open(newline="", encoding="utf-8") as fh:
            got = list(csv.DictReader(fh))
        if not got or list(got[0]) != [c for c, _ in breaks.COLUMNS]:
            problems.append("known_breaks.csv: not the known-breaks columns")
        elif {r["date"] for r in got} != set(breaks.DATES):
            problems.append("known_breaks.csv: not every known break")
    xlsx = pack / START_XLSX
    if xlsx.exists():
        from openpyxl import load_workbook

        wb = load_workbook(xlsx, read_only=True)
        text = " ".join(str(r[0] or "") for r in wb["Read me"].iter_rows(values_only=True))
        sheets = wb.sheetnames
        wb.close()
        if "90 views" not in text or NOT_MEDICAL not in text or "90 or more" not in text:
            problems.append(f"{START_XLSX}: the read-me sheet lacks the threshold or notice")
        if not {starthere.SHEET_START, starthere.SHEET_COLUMNS} <= set(sheets):
            problems.append(f"{START_XLSX}: no 'Start here' or 'Columns' sheet")
    png = pack / COVER
    if png.exists():
        if png_size(png) != COVER_SIZE:
            problems.append(f"{COVER}: not {COVER_SIZE[0]} x {COVER_SIZE[1]}")
        if assets is not None and sha256(png) != sha256(assets / COVER):
            problems.append(f"{COVER}: not the tracked cover (SHA-256)")
    if raw is not None:
        problems += raw_name_problems(raw)
    return problems


RAW_NAME = re.compile(r"^(Q[1-9][0-9]*(\.old-[0-9a-f]{8})?|[a-z0-9-]+\.wikipedia)\.json\.gz$")


def raw_name_problems(raw: Path) -> list[str]:
    """Raw answers are named by Wikidata id or Wikipedia, never by title."""
    out = []
    for folder in ("views", "totals", "renames"):
        for p in (raw / folder).rglob("*.gz") if (raw / folder).exists() else []:
            if not RAW_NAME.match(p.name):
                out.append(f"raw {p.relative_to(raw)}: not named by id")
                if len(out) >= 5:
                    return out
    return out
