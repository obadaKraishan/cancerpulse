"""The start-here files: a table a person can open and chart in a spreadsheet.

``00_start_here.csv`` has one row per topic and month, from July 2015 to the last month of the
span. Each row holds the topic's views in English Wikipedia and in all Wikipedias together,
with English Wikipedia's total views that month beside them. Topics come in order of their
views over the whole span; months come in order within each topic. About 54,000 rows, well
under a spreadsheet's 1,048,576.

A month in which a topic has no series row is empty, never 0: the API listed no views for its
articles that month, and the series' first day (in ``series``) tells whether the page existed.
Inside a series, a day the API did not list is a 0 in the daily table, so a monthly sum is
exact.

``00_start_here.xlsx`` holds the same rows with a Read me sheet, a Columns sheet that explains
each column, the calendar and the fields of every table. Its zip entries and document times
are fixed, so the same rows give the same bytes.
"""

from __future__ import annotations

import io
import re
import zipfile
from calendar import monthrange
from datetime import date
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

EN = "en.wikipedia"
FIRST_MONTH = date(2015, 7, 1)
EXCEL_ROWS = 1_048_576
SHEET_START = "Start here"
SHEET_COLUMNS = "Columns"

#: The columns, their types and meanings (``fields.csv`` and the workbook's Columns sheet).
COLUMNS: list[tuple[str, pa.DataType, str, str]] = [
    ("month", pa.string(), "The month, YYYY-MM.", "2015-07 to the span's last month"),
    ("qid", pa.string(), "The topic's Wikidata item.", "Q followed by digits"),
    ("kind", pa.string(), "What the topic is.", "cancer, screening, treatment, prevention"),
    ("name", pa.string(), "The English Wikipedia article's title, else Wikidata's English label.",
     "text"),
    ("days", pa.int64(), "Days of the month inside the span (the first and last months may be "
     "short).", "1 to 31"),
    ("views_en", pa.int64(), "Views of the topic's English Wikipedia article that month by people "
     "(agent user). Empty when it has no English article or no series row that month.", ">= 0"),
    ("views_all_wikipedias", pa.int64(), "Views of the topic's articles in every Wikipedia of the "
     "release that month, added. Empty when no series has a row that month.", ">= 0"),
    ("wikipedias_counted", pa.int64(), "How many Wikipedias' series have a row that month (the "
     "articles added in views_all_wikipedias).", ">= 0"),
    ("en_wikipedia_total", pa.int64(), "All views of English Wikipedia that month by people "
     "(agent user), from totals_daily.", ">= 0"),
    ("en_per_million", pa.float64(), "views_en per million views of English Wikipedia that month "
     "(views_en / en_wikipedia_total x 1,000,000), rounded to 3 decimals.", ">= 0"),
]  # fmt: skip
SCHEMA = pa.schema([(n, t) for n, t, _, _ in COLUMNS])


def _month_key(dates: pa.Array) -> pa.Array:
    return pc.add(pc.multiply(pc.year(dates), 100), pc.month(dates))


def months(end: date) -> list[date]:
    out, d = [], FIRST_MONTH
    while d <= end:
        out.append(d)
        d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return out


def table(tables_dir: Path, end: date) -> pa.Table:
    """The start-here rows from the built tables."""
    lang = pq.read_table(tables_dir / "views_language_daily.parquet",
                         columns=["date", "qid", "project", "views"])  # fmt: skip
    key = _month_key(lang["date"])
    by = pa.table({"qid": lang["qid"], "month": key, "project": lang["project"],
                   "views": lang["views"]})  # fmt: skip
    del lang
    per = by.group_by(["qid", "month", "project"]).aggregate([("views", "sum")])
    allw = per.group_by(["qid", "month"]).aggregate([("views_sum", "sum"), ([], "count_all")])
    en = per.filter(pc.equal(per["project"], EN))
    all_views = {(r["qid"], r["month"]): (r["views_sum_sum"], r["count_all"])
                 for r in allw.to_pylist()}  # fmt: skip
    en_views = {(r["qid"], r["month"]): r["views_sum"] for r in en.to_pylist()}
    tot = pq.read_table(tables_dir / "totals_daily.parquet", columns=["date", "project", "views"])
    tot = tot.filter(pc.equal(tot["project"], EN))
    tkey = _month_key(tot["date"])
    tsum = (
        pa.table({"month": tkey, "views": tot["views"]})
        .group_by(["month"])
        .aggregate([("views", "sum")])
    )
    en_total = {r["month"]: r["views_sum"] for r in tsum.to_pylist()}
    topics = pq.read_table(tables_dir / "topics.parquet").to_pylist()
    rank = {}
    for (q, _), (v, _) in all_views.items():
        rank[q] = rank.get(q, 0) + v
    topics.sort(key=lambda t: (-rank.get(t["qid"], 0), t["qid"]))
    ms = months(end)
    rows: dict[str, list[Any]] = {n: [] for n, _, _, _ in COLUMNS}
    for t in topics:
        for m in ms:
            k = m.year * 100 + m.month
            last = monthrange(m.year, m.month)[1]
            days = (min(end, date(m.year, m.month, last)) - m).days + 1
            v_all, counted = all_views.get((t["qid"], k), (None, 0))
            v_en = en_views.get((t["qid"], k))
            total = en_total.get(k)
            per_million = round(v_en / total * 1e6, 3) if v_en is not None and total else None
            for name, value in (
                ("month", f"{m:%Y-%m}"), ("qid", t["qid"]), ("kind", t["kind"]),
                ("name", t["en_title"] or t["label_en"] or ""), ("days", days),
                ("views_en", v_en), ("views_all_wikipedias", v_all),
                ("wikipedias_counted", counted), ("en_wikipedia_total", total),
                ("en_per_million", per_million),
            ):  # fmt: skip
                rows[name].append(value)
    return pa.table(rows, schema=SCHEMA)


def _fixed_zip(data: bytes, when: date) -> bytes:
    """The workbook's bytes with fixed entry times and document dates."""
    stamp = f"{when.isoformat()}T00:00:00Z"
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            body = src.read(info.filename)
            if info.filename == "docProps/core.xml":
                body = re.sub(rb"(<dcterms:(created|modified)[^>]*>)[^<]*(</dcterms:\2>)",
                              lambda m: m.group(1) + stamp.encode() + m.group(3), body)  # fmt: skip
            fixed = zipfile.ZipInfo(info.filename, date_time=(1980, 1, 1, 0, 0, 0))
            fixed.compress_type = zipfile.ZIP_DEFLATED
            fixed.external_attr = info.external_attr
            dst.writestr(fixed, body, compresslevel=9)
    return out.getvalue()


def write_workbook(
    path: Path,
    start: pa.Table,
    readme: list[str],
    calendar: pa.Table,
    fields: list[list[str]],
    when: date,
) -> None:
    """Read me, Start here, Columns, Calendar and Fields, with fixed times."""
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font

    wb = Workbook(write_only=True)
    bold = Font(bold=True)

    def sheet(title: str, header: list[str], rows: Any, width: dict[str, int] | None = None):
        s = wb.create_sheet(title)
        for col, w in (width or {}).items():
            s.column_dimensions[col].width = w
        s.freeze_panes = "A2"
        cells = []
        for h in header:
            c = WriteOnlyCell(s, value=h)
            c.font = bold
            cells.append(c)
        s.append(cells)
        for r in rows:
            s.append(r)

    s = wb.create_sheet("Read me")
    s.column_dimensions["A"].width = 110
    first = WriteOnlyCell(s, value=readme[0])
    first.font = Font(bold=True, size=13)
    s.append([first])
    for line in readme[1:]:
        s.append([line])
    names = start.column_names
    sheet(SHEET_START, names, ([r[c] for c in names] for r in start.to_pylist()),
          {"D": 40, "B": 12})  # fmt: skip
    sheet(SHEET_COLUMNS, ["column", "type", "meaning", "allowed_values"],
          ([n, _type_words(t), m, a] for n, t, m, a in COLUMNS), {"C": 100})  # fmt: skip
    cols = ["start", "end", "kind", "name", "body", "source_url", "topics"]
    sheet("Calendar", cols, ([r[c] for c in cols] for r in calendar.to_pylist()))
    sheet("Fields", ["table", "column", "type", "meaning", "allowed_values", "license"], fields)
    wb.properties.creator = "CancerPulse"
    buf = io.BytesIO()
    wb.save(buf)
    path.write_bytes(_fixed_zip(buf.getvalue(), when))


def _type_words(t: pa.DataType) -> str:
    if pa.types.is_integer(t):
        return "integer"
    if pa.types.is_floating(t):
        return "decimal"
    return "string"
