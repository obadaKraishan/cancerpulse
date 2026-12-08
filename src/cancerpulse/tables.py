"""Build the released tables from a frozen topic set and the raw answers.

Inputs: ``data/topics/v<N>/`` (topics and series), the backfill's raw answers on the drive,
the renames found (``renames.json``, optional), the country extract and the calendar. Outputs:
one Parquet file per table in ``data/build/tables/`` (``views_language_daily`` is written in
batches, so memory stays small). Nothing here sends a request.

The language series: views of the article's title from its first day with views to the span's
last day; the API leaves out days without views, which are zeros. A renamed article's old
titles (found in the move log) add their views: before the move, the old title's views are the
article's; after it, the old title is a redirect whose readers reach the article
(NewsAttention's method). The day of the move counts both titles. An old title's views come
from every window that holds an answer for it (the backfill's and each weekly update's), and a
build stops when they do not reach the span's last day, as it does for the series itself. Each
old title of a series counts once, however often the renames file lists it (an article moved
into its present title twice is listed twice).
"""

from __future__ import annotations

import csv
import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from cancerpulse import backfill, country
from cancerpulse.events import read_events
from cancerpulse.review import read_series
from cancerpulse.schema import ARROW, COUNTRY_THRESHOLD, RENAME_OUTCOMES
from cancerpulse.topics import read_topics

LATE_AFTER = backfill.START + timedelta(days=backfill.LATE_START_DAYS)
#: Wikimedia projects named like a Wikipedia that are not a language edition. Their series are
#: left out of the release, with the reason the card gives.
NOT_LANGUAGE_EDITIONS = {
    "abstract.wikipedia": "Abstract Wikipedia renders its pages from Wikidata; it is not a "
    "language edition",
}
BATCH_SERIES = 200
EPOCH = date(1970, 1, 1)

Say = Callable[[str], None]


@dataclass
class Rename:
    old_title: str
    moved: date
    path: Path  # the old title's first raw answer (the backfill's), as the renames file names it


@dataclass
class Renames:
    #: Each series checked and its finding (``renames.check``'s outcome).
    checked: dict[tuple[str, str], str] = field(default_factory=dict)
    joins: dict[tuple[str, str], list[Rename]] = field(default_factory=dict)


def read_renames(path: Path | None, raw: Path) -> Renames:
    """``renames.json``: ``{"checked": [[qid, project, outcome], ...], "joins": [{"qid",
    "project", "old_title", "moved", "path"}, ...]}`` (paths relative to ``raw``). An entry
    without an outcome (an earlier format) counts as checked with no rename found."""
    if path is None or not path.exists():
        return Renames()
    data = json.loads(path.read_text(encoding="utf-8"))
    out = Renames(
        checked={(c[0], c[1]): (c[2] if len(c) > 2 else "no_redirect")
                 for c in data.get("checked", [])}
    )  # fmt: skip
    for j in data.get("joins", []):
        out.joins.setdefault((j["qid"], j["project"]), []).append(
            Rename(j["old_title"], date.fromisoformat(j["moved"]), raw / j["path"])
        )
    return out


def once_each(joins: Iterable[Rename]) -> list[Rename]:
    """A series' joins with each old title once, in the file's order. The move log has one
    entry for every move, so an article moved into its present title twice from the same old
    title is listed twice; the old title's views are still one set of views. (Version 0.1.0
    added every listing, and so counted three old titles twice.)"""
    first: dict[str, Rename] = {}
    for r in joins:
        first.setdefault(r.old_title, r)
    return list(first.values())


def old_title_values(
    raw: Path,
    windows: list[tuple[date, date]],
    cover: backfill.Cover | None,
    key: tuple[str, str],
    rename: Rename,
    end: date,
) -> dict[date, int]:
    """One old title's views from every window that holds an answer for it (the backfill's and
    each weekly update's; :func:`backfill.old_title_path` names them). A window in ``cover``
    counts only up to its published day. Raises when the answers do not reach ``end``: a series
    is never built without its old titles' days, and no day they were asked too early for
    becomes a day without their views."""
    qid, project = key
    values, _, reach = backfill.merged_values(
        raw, windows,
        lambda a, b: backfill.old_title_path(raw, a, b, project, qid, rename.old_title),
        cover,
    )  # fmt: skip
    if reach is None or reach < end:
        raise FileNotFoundError(
            f"no raw answer up to {end} for an old title of {key}: run the update"
            + _too_early(cover)
        )
    return values


def joined_values(values: dict[date, int], olds: Iterable[dict[date, int]]) -> dict[date, int]:
    """Add each old title's views to the series (all of them: before the move they were the
    article's, after it they reach the article through the redirect). ``olds``: one set of
    views for each old title of the series (:func:`once_each`)."""
    out = dict(values)
    for old in olds:
        for d, v in old.items():
            out[d] = out.get(d, 0) + v
    return out


def rename_check(found: str | None, joins: list[Rename], late_start: bool) -> str:
    """The series' ``rename_check``: the finding if it was checked; otherwise ``not_late`` for a
    series that starts by 2015-07-31 and ``not_checked`` for one that starts later."""
    if joins:
        return "renamed"
    if found is not None:
        return RENAME_OUTCOMES.get(found, "no_rename_found")
    return "not_checked" if late_start else "not_late"


def daily_rows(values: dict[date, int], end: date) -> tuple[date | None, list[int]]:
    """The first day with views and the views of every day from it to ``end``."""
    first = backfill.first_with_views(values)
    if first is None:
        return None, []
    n = (end - first).days + 1
    return first, [values.get(first + timedelta(days=i), 0) for i in range(n)]


def _date_array(first: date, n: int) -> pa.Array:
    start = (first - EPOCH).days
    return pa.array(range(start, start + n), pa.int32()).cast(pa.date32())


def build_language(
    raw: Path,
    series: list[dict[str, str]],
    windows: list[tuple[date, date]],
    end: date,
    out: Path,
    renames: Renames,
    say: Say = print,
    cover: backfill.Cover | None = None,
) -> list[dict[str, Any]]:
    """Write ``views_language_daily`` (every day to ``end``, from the fetch ``windows``) and
    return the ``series`` rows. A window in ``cover`` (fetched before the API had published its
    last days) counts only up to its published day, so those days are never written as zeros:
    a series without an answer up to ``end`` stops the build."""
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".part")
    schema = ARROW["views_language_daily"]
    rows_out: list[dict[str, Any]] = []
    batch: dict[str, list[pa.Array]] = {"date": [], "qid": [], "project": [], "views": []}
    with pq.ParquetWriter(tmp, schema, compression="zstd") as writer:

        def flush() -> None:
            if not batch["date"]:
                return
            table = pa.table({k: pa.concat_arrays(v) for k, v in batch.items()}, schema=schema)
            writer.write_table(table)
            for v in batch.values():
                v.clear()

        for i, s in enumerate(series, start=1):
            key = (s["qid"], s["project"])
            own, answered, reach = backfill.merged_values(
                raw, windows,
                lambda a, b, s=s: backfill.views_path(raw, a, b, s["project"], s["qid"]),
                cover,
            )  # fmt: skip
            if answered is None or reach is None or reach < end:
                raise FileNotFoundError(
                    f"no raw answer up to {end} for {key}: run the backfill" + _too_early(cover)
                )
            joins = renames.joins.get(key, [])
            values = joined_values(
                own, [old_title_values(raw, windows, cover, key, r, end) for r in once_each(joins)]
            )
            values = {d: v for d, v in values.items() if d <= end}
            first, views = daily_rows(values, end)
            status = 200 if answered == 200 or views else 404
            if views:
                n = len(views)
                batch["date"].append(_date_array(first, n))
                batch["qid"].append(pa.array([s["qid"]] * n, pa.string()))
                batch["project"].append(pa.array([s["project"]] * n, pa.string()))
                batch["views"].append(pa.array(views, pa.int64()))
            rows_out.append(
                {
                    "qid": s["qid"], "project": s["project"], "title": s["title"],
                    "core": s.get("core") == "1", "status": status, "first_day": first,
                    "last_day": end if views else None, "rows": len(views),
                    "total_views": sum(views),
                    "late_start": bool(first and first > LATE_AFTER),
                    "rename_check": rename_check(renames.checked.get(key), joins,
                                                 bool(first and first > LATE_AFTER)),
                    "old_titles": "|".join(sorted({r.old_title for r in joins})),
                }
            )  # fmt: skip
            if i % BATCH_SERIES == 0:
                flush()
                say(f"language: {i:,} of {len(series):,} series")
        flush()
    tmp.replace(out)
    return rows_out


def _too_early(cover: backfill.Cover | None) -> str:
    """Words for a missing answer when a window was fetched before its days were published."""
    if not cover:
        return ""
    return (
        " (a window was fetched before the API had published its last days, and those days "
        "are never written as zeros: run the update again)"
    )


def build_totals(
    raw: Path,
    projects: list[str],
    windows: list[tuple[date, date]],
    end: date,
    cover: backfill.Cover | None = None,
) -> pa.Table:
    """Each Wikipedia's daily ``user`` totals, with its ``automated`` totals where they were
    fetched (the core Wikipedias). A day the API did not list is no row, never a zero. A window
    in ``cover`` counts only up to its published day."""
    dates, names, views, automated = [], [], [], []
    for project in projects:
        values, _, reach = backfill.merged_values(
            raw, windows, lambda a, b, p=project: backfill.totals_path(raw, a, b, p), cover
        )
        if reach is None or reach < end:
            raise FileNotFoundError(
                f"no totals up to {end} for {project}: run the totals first" + _too_early(cover)
            )
        auto, _, _ = backfill.merged_values(
            raw, windows,
            lambda a, b, p=project: backfill.totals_path(raw, a, b, p, "automated"),
            cover,
        )  # fmt: skip
        for d, v in sorted((d, v) for d, v in values.items() if d <= end):
            dates.append(d)
            names.append(project)
            views.append(v)
            automated.append(auto.get(d))
    return pa.table({"date": dates, "project": names, "views": views,
                     "views_automated": automated}, schema=ARROW["totals_daily"])  # fmt: skip


def build_country(extract_dir: Path, pairs: set[tuple[str, str]]) -> pa.Table:
    t = country.load(extract_dir, pairs)
    t = t.sort_by([("date", "ascending"), ("item_id", "ascending"), ("project", "ascending"),
                   ("country", "ascending"), ("page_id", "ascending")])  # fmt: skip
    return pa.table(
        {
            "date": t["date"], "qid": t["item_id"], "project": t["project"],
            "country": t["country"], "page_id": t["page_id"], "views_dp": t["views_dp"],
            "release_threshold": pa.array([COUNTRY_THRESHOLD] * t.num_rows, pa.int64()),
        },
        schema=ARROW["views_country_daily"],
    )  # fmt: skip


def topics_table(path: Path, wikipedias: dict[str, int] | None = None) -> pa.Table:
    """The topics, with ``wikipedias`` recounted from the series kept (topics left with none
    are dropped) when ``wikipedias`` is given."""
    with path.open(newline="", encoding="utf-8") as fh:
        raw_rows = list(csv.DictReader(fh))
    by_qid = {t.qid: t for t in read_topics(path)}
    rows = []
    for r in raw_rows:
        t = by_qid[r["qid"]]
        if wikipedias is not None:
            if not wikipedias.get(t.qid):
                continue
            t = t.model_copy(update={"wikipedias": wikipedias[t.qid]})
        row = t.model_dump()
        for key in ("icd10", "icd10cm", "icd11"):
            row[key] = "|".join(row[key])
        row["few_wikipedias"] = t.wikipedias < 5
        rows.append(row)
    return pa.Table.from_pylist(rows, schema=ARROW["topics"])


def calendar_table(path: Path, topics: set[str] | None = None) -> pa.Table:
    """The calendar; with ``topics``, links to topics outside the release are dropped."""
    rows = []
    for e in read_events(path):
        row = e.model_dump()
        kept = [q for q in e.topics if topics is None or q in topics]
        row["topics"] = "|".join(kept)
        rows.append(row)
    return pa.Table.from_pylist(rows, schema=ARROW["calendar"])


def write(table: pa.Table, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    pq.write_table(table, tmp, compression="zstd")
    tmp.replace(path)


def not_articles(path: Path) -> set[tuple[str, str]]:
    """Series whose title was a redirect or missing when checked (``backfill titles``)."""
    if not path.exists():
        return set()
    data = json.loads(path.read_text(encoding="utf-8"))
    return {(x["qid"], x["project"]) for x in data.get("not_articles", [])}


def released(series: list[dict[str, str]], build: Path) -> tuple[list[dict[str, str]], dict]:
    """The series of the release: without titles that were not articles and without projects
    that are not language editions. Returns them and the counts left out."""
    left_out = not_articles(build / "backfill" / "titles.json")
    kept, counts = [], {"not_articles": 0, "not_language_editions": 0}
    for s in series:
        if (s["qid"], s["project"]) in left_out:
            counts["not_articles"] += 1
        elif s["project"] in NOT_LANGUAGE_EDITIONS:
            counts["not_language_editions"] += 1
        else:
            kept.append(s)
    return kept, counts


def build_all(
    topic_dir: Path,
    raw: Path,
    build: Path,
    calendar_csv: Path,
    end: date,
    start: date = backfill.START,
    say: Say = print,
) -> dict[str, int]:
    """Every table into ``build/tables``; returns the rows of each."""
    out = build / "tables"
    series, left = released(read_series(topic_dir / "series.csv"), build)
    wikipedias: dict[str, int] = {}
    for s in series:
        wikipedias[s["qid"]] = wikipedias.get(s["qid"], 0) + 1
    renames = read_renames(build / "renames" / "renames.json", raw)
    windows = backfill.window_folders(raw, "views")
    cover = backfill.window_cover(raw)
    rows = build_language(
        raw, series, windows, end, out / "views_language_daily.parquet", renames, say, cover
    )
    counts = {"views_language_daily": pq.ParquetFile(out / "views_language_daily.parquet")
              .metadata.num_rows}  # fmt: skip
    tables = {
        "topics": topics_table(topic_dir / "topics.csv", wikipedias),
        "series": pa.Table.from_pylist(rows, schema=ARROW["series"]),
        "totals_daily": build_totals(
            raw,
            sorted({s["project"] for s in series}),
            backfill.window_folders(raw, "totals"),
            end,
            cover,
        ),
        "views_country_daily": build_country(
            build / "country" / "days", {(s["qid"], s["project"]) for s in series}
        ),
        "calendar": calendar_table(calendar_csv, set(wikipedias)),
    }
    for name, table in tables.items():
        write(table, out / f"{name}.parquet")
        counts[name] = table.num_rows
    counts["series_left_out_not_articles"] = left["not_articles"]
    counts["series_left_out_not_language_editions"] = left["not_language_editions"]
    (out / "counts.json").write_text(json.dumps(counts, indent=1) + "\n", encoding="utf-8")
    return counts


def steps_on_time(tables_dir: Path, factor: int = 8, least: int = 3000) -> tuple[int, int]:
    """Core series that start on time and whose views in two months reach ``factor`` times those
    of the two months before (and at least ``least`` views): candidates for a rename that the
    late-start check cannot see, or for a real event. Returns (candidates, core on-time series)."""
    series = pq.read_table(tables_dir / "series.parquet").to_pylist()
    on_time = {(r["qid"], r["project"]) for r in series
               if r["core"] and not r["late_start"] and r["status"] == 200}  # fmt: skip
    core = sorted({p for _, p in on_time})
    lang = pq.read_table(tables_dir / "views_language_daily.parquet",
                         filters=[("project", "in", core)] if core else None)  # fmt: skip
    month = pc.add(pc.multiply(pc.year(lang["date"]), 100), pc.month(lang["date"]))
    sums = pa.table({"q": lang["qid"], "p": lang["project"], "m": month, "v": lang["views"]})
    by: dict[tuple[str, str], dict[int, int]] = {}
    for r in sums.group_by(["q", "p", "m"]).aggregate([("v", "sum")]).to_pylist():
        by.setdefault((r["q"], r["p"]), {})[r["m"]] = r["v_sum"]
    found = 0
    for key in on_time:
        vals = [v for _, v in sorted(by.get(key, {}).items())]
        for i in range(2, len(vals) - 1):
            after, before = vals[i] + vals[i + 1], vals[i - 2] + vals[i - 1]
            if after >= least and after >= factor * max(before, 1):
                found += 1
                break
    return found, len(on_time)
