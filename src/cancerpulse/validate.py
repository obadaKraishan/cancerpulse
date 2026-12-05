"""Check the built tables before anything is packed: schemas, keys, links between tables,
values and the rules of the release. Returns a list of problems (empty when all is well).

- every table has exactly its schema (:data:`cancerpulse.schema.ARROW`);
- keys are unique; every series' item is a topic; every daily row's series is in ``series``;
  every calendar topic is a topic;
- a series' rows cover every day from its first day to its last, and nothing else;
- views are never negative; dates stay inside the span (country rows from 2023-02-06);
- the country table holds no row below the release threshold (90), no zero and no empty count;
- ``totals_daily`` has a row for every day of every series' span in its Wikipedia, except the
  days listed in ``data/known_gaps.csv`` (where the source lists none); a listed gap has no row;
- every row of the small tables, and a spread sample of the large ones, passes its model;
- no table or column holds people.
"""

from __future__ import annotations

import csv
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from pydantic import ValidationError

from cancerpulse import backfill, country
from cancerpulse.schema import ARROW, COUNTRY_THRESHOLD, KEYS, TABLES, to_model

PEOPLE_WORDS = ("person", "people", "user_name", "username", "editor", "patient", "figure")
SMALL = ("topics", "series", "calendar")


def _duplicates(table: pa.Table, keys: tuple[str, ...]) -> int:
    if table.num_rows == 0:
        return 0
    counted = table.group_by(list(keys)).aggregate([([], "count_all")])
    return pc.sum(pc.greater(counted["count_all"], 1)).as_py() or 0


def _pairs(table: pa.Table) -> set[tuple[str, str]]:
    return set(zip(table["qid"].to_pylist(), table["project"].to_pylist(), strict=True))


def _models(name: str, table: pa.Table, sample: int) -> list[str]:
    n = table.num_rows
    step = 1 if name in SMALL or n <= sample else max(n // sample, 1)
    problems = []
    for i in range(0, n, step):
        row = table.slice(i, 1).to_pylist()[0]
        try:
            to_model(name, row)
        except ValidationError as exc:
            problems.append(f"{name} row {i}: {exc.errors()[0]['msg']}")
            if len(problems) >= 5:
                break
    return problems


def read_known_gaps(path: Path | None) -> set[tuple[str, str, date]]:
    """``(table, project, day)`` where the source lists no row (``data/known_gaps.csv``)."""
    if path is None or not path.exists():
        return set()
    with path.open(newline="", encoding="utf-8") as fh:
        return {(r["table"], r["project"], date.fromisoformat(r["date"]))
                for r in csv.DictReader(fh)}  # fmt: skip


def totals_coverage(
    series: pa.Table, totals: pa.Table, gaps: set[tuple[str, str, date]]
) -> list[str]:
    """Days of a series' span without a total for its Wikipedia (the denominator), other than
    the known gaps; and known gaps that do have a row."""
    days: dict[str, set[date]] = {}
    for d, p in zip(totals["date"].to_pylist(), totals["project"].to_pylist(), strict=True):
        days.setdefault(p, set()).add(d)
    allowed = {(p, d) for t, p, d in gaps if t == "totals_daily"}
    problems, missing = [], 0
    for s in series.to_pylist():
        if not s["first_day"] or not s["last_day"]:
            continue
        have = days.get(s["project"], set())
        n = (s["last_day"] - s["first_day"]).days + 1
        for i in range(n):
            d = s["first_day"] + timedelta(days=i)
            if d not in have and (s["project"], d) not in allowed:
                missing += 1
                if missing <= 3:
                    problems.append(f"totals_daily: no total for {s['project']} on {d}, a day of "
                                    f"series {s['qid']}")  # fmt: skip
    if missing > 3:
        problems.append(f"totals_daily: {missing} series-days without a total in all")
    for p, d in sorted(allowed):
        if d in days.get(p, set()):
            problems.append(f"known_gaps: {p} on {d} is listed as a gap but has a total")
    return problems


def check(
    tables_dir: Path, end: date, sample: int = 2000, known_gaps: Path | None = None
) -> dict[str, Any]:
    problems: list[str] = []
    t: dict[str, pa.Table] = {}
    for name in TABLES:
        path = tables_dir / f"{name}.parquet"
        if not path.exists():
            problems.append(f"{name}: missing")
            continue
        table = pq.read_table(path)
        if not table.schema.equals(ARROW[name]):
            problems.append(f"{name}: schema differs from the release schema")
        t[name] = table
        for col in table.column_names:
            if any(w in col for w in PEOPLE_WORDS):
                problems.append(f"{name}: column {col!r} looks like it holds people")
    for extra in sorted(p.stem for p in tables_dir.glob("*.parquet")):
        if extra not in TABLES:
            problems.append(f"{extra}: not a release table")
    if any(p.endswith(("missing", "schema differs from the release schema")) for p in problems):
        # The rules below read the release columns: a table without them stops here.
        return {"problems": problems, "rows": {k: v.num_rows for k, v in t.items()}}

    for name, table in t.items():
        dup = _duplicates(table, KEYS[name])
        if dup:
            problems.append(f"{name}: {dup} duplicate keys {KEYS[name]}")
        problems += _models(name, table, sample)

    topics = set(t["topics"]["qid"].to_pylist())
    series = t["series"]
    pairs = _pairs(series)
    if set(series["qid"].to_pylist()) - topics:
        problems.append("series: items that are not topics")
    if topics - set(series["qid"].to_pylist()):
        problems.append("topics: items without any series")
    lang = t["views_language_daily"]
    if _pairs(lang.select(["qid", "project"]).group_by(["qid", "project"]).aggregate([])) - pairs:
        problems.append("views_language_daily: rows for series not in series")
    counted = lang.group_by(["qid", "project"]).aggregate(
        [([], "count_all"), ("date", "min"), ("date", "max"), ("views", "sum")]
    )
    got = {
        (r["qid"], r["project"]): (r["count_all"], r["date_min"], r["date_max"], r["views_sum"])
        for r in counted.to_pylist()
    }
    for s in series.to_pylist():
        want = (s["rows"], s["first_day"], s["last_day"], s["total_views"])
        have = got.get((s["qid"], s["project"]), (0, None, None, 0))
        if s["rows"] == 0 and have[0] == 0:
            continue
        if have != want:
            problems.append(f"series {s['qid']} {s['project']}: rows/days/views do not match")
            if sum(p.startswith("series Q") for p in problems) >= 5:
                break
    for name in ("views_language_daily", "totals_daily", "views_country_daily"):
        table = t[name]
        if table.num_rows == 0:
            continue
        low = backfill.START if name != "views_country_daily" else country.FIRST_DAY
        if pc.min(table["date"]).as_py() < low or pc.max(table["date"]).as_py() > end:
            problems.append(f"{name}: dates outside {low} to {end}")
        col = "views_dp" if name == "views_country_daily" else "views"
        if table[col].null_count:
            problems.append(f"{name}: empty counts")
        if pc.min(table[col]).as_py() < 0:
            problems.append(f"{name}: negative counts")
    cty = t["views_country_daily"]
    if cty.num_rows:
        if pc.min(cty["views_dp"]).as_py() < COUNTRY_THRESHOLD:
            problems.append("views_country_daily: a row below the release threshold (90)")
        if pc.any(pc.not_equal(cty["release_threshold"], COUNTRY_THRESHOLD)).as_py():
            problems.append("views_country_daily: release_threshold is not 90 everywhere")
        if _pairs(cty) - pairs:
            problems.append("views_country_daily: rows for series not in series")
    totals_projects = set(t["totals_daily"]["project"].to_pylist())
    if {p for _, p in pairs} - totals_projects:
        problems.append("totals_daily: Wikipedias of the series without totals")
    problems += totals_coverage(series, t["totals_daily"], read_known_gaps(known_gaps))
    auto = t["totals_daily"]["views_automated"]
    if auto.null_count < auto.length() and pc.min(auto).as_py() < 0:
        problems.append("totals_daily: negative automated counts")
    for e in t["calendar"]["topics"].to_pylist():
        if set(q for q in (e or "").split("|") if q) - topics:
            problems.append("calendar: a topic that is not in topics")
            break
    return {"problems": problems, "rows": {k: v.num_rows for k, v in t.items()}}
