"""The thin country table: the topic set's rows in Wikimedia's differentially private files.

Wikimedia publishes one file a day (``country_project_page``, from 2023-02-06): page views by
country, Wikipedia and page, with noise added, and only rows whose noisy count is **above 90**
for lower-risk countries (550 or 1,000 for medium and higher-risk countries). CancerPulse reads
those files where they already are (another project of the same maintainer keeps them, and they
are read in place, never changed or moved; days it lacks may be in this project's own
``data/raw/dp/``) and keeps the rows of the topic set's Wikidata items.

The counts are used exactly as published: the noise is never removed, a missing row is never a
zero, and nothing is filled in. Each day's extract is a small Parquet file named by the day.
"""

from __future__ import annotations

import json
import os
import statistics
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as pacsv
import pyarrow.parquet as pq

from cancerpulse import durable

FIRST_DAY = date(2023, 2, 6)
THRESHOLD = 90
COLUMNS7 = ["country_name", "country", "project", "page_id", "page_title", "item_id", "gbc"]
COLUMNS6 = COLUMNS7[1:]
EXTRACT_SCHEMA = pa.schema(
    [
        ("date", pa.date32()),
        ("item_id", pa.string()),
        ("project", pa.string()),
        ("country", pa.string()),
        ("page_id", pa.int64()),
        ("views_dp", pa.int64()),
    ]
)

Say = Callable[[str], None]


def columns_of(path: Path) -> list[str]:
    """The file's layout: seven columns (country name and code) or six (as in the README)."""
    with path.open("rb") as fh:
        first = fh.readline().decode("utf-8", "replace").rstrip("\n")
    return COLUMNS7 if first.count("\t") == 6 else COLUMNS6


def read_day(path: Path, qids: set[str], day: date) -> tuple[pa.Table, dict[str, Any]]:
    """The rows of ``qids`` in one daily file, and counts about the file."""
    names = columns_of(path)
    skipped = 0

    def skip(_row: Any) -> str:
        nonlocal skipped
        skipped += 1
        return "skip"

    table = pacsv.read_csv(
        path,
        read_options=pacsv.ReadOptions(column_names=names, block_size=1 << 24),
        parse_options=pacsv.ParseOptions(
            delimiter="\t", quote_char=False, invalid_row_handler=skip
        ),
        convert_options=pacsv.ConvertOptions(
            column_types={n: pa.string() for n in names if n != "gbc"} | {"gbc": pa.float64()},
            include_columns=["country", "project", "page_id", "item_id", "gbc"],
        ),
    )
    stats: dict[str, Any] = {
        "day": day.isoformat(),
        "file_bytes": path.stat().st_size,
        "rows_read": table.num_rows,
        "rows_skipped": skipped,
        "countries_published": pc.count_distinct(table["country"]).as_py(),
        "min_views_dp_in_file": pc.min(table["gbc"]).as_py() if table.num_rows else None,
    }
    kept = table.filter(pc.is_in(table["item_id"], value_set=pa.array(sorted(qids))))
    out = pa.table(
        {
            "date": pa.array([day] * kept.num_rows, pa.date32()),
            "item_id": kept["item_id"],
            "project": kept["project"],
            "country": kept["country"],
            "page_id": pc.cast(kept["page_id"], pa.int64()),
            "views_dp": pc.cast(kept["gbc"], pa.int64()),
        },
        schema=EXTRACT_SCHEMA,
    )
    stats["rows_kept"] = out.num_rows
    return out, stats


def find_file(sources: Iterable[Path], day: date) -> Path | None:
    """The first non-empty daily file among the sources (in order)."""
    for folder in sources:
        path = Path(folder) / f"{day.isoformat()}.tsv"
        if path.exists() and path.stat().st_size > 0:
            return path
    return None


def extract(
    sources: list[Path],
    qids: set[str],
    first: date,
    last: date,
    out_dir: Path,
    say: Say = print,
) -> dict[str, int]:
    """Extract every day from ``first`` to ``last``; days already extracted from a file of the
    same size are skipped (so a stopped run resumes). Days with no file are recorded.

    A day has no file only when the folders are there to look in: when ``out_dir`` or a source
    is no longer there (its drive went away, during the run or before it), the run stops with
    :class:`durable.StoreGone`, and no day is recorded or changed. A source that does not exist
    at all at the start, not even as a link with nothing behind it, is left out."""
    durable.make(out_dir)
    folders = (out_dir, *(s for s in sources if os.path.lexists(s)))
    tally: Counter[str] = Counter()
    day = first
    try:
        while day <= last:
            durable.require(*folders)
            try:
                outcome = extract_day(sources, qids, day, out_dir, folders)
            except durable.StoreGone:
                raise
            except Exception:
                durable.require(*folders)
                raise
            tally[outcome] += 1
            if outcome == "read" and tally["read"] % 100 == 0:
                say(f"country: {tally['read']:,} days read (at {day})")
            day += timedelta(days=1)
    except durable.StoreGone as exc:
        say(f"country: stopped at {day}, {tally['read']:,} days read: {exc} The next start reads "
            "only the days left.")  # fmt: skip
        raise
    return dict(tally)


def extract_day(
    sources: list[Path], qids: set[str], day: date, out_dir: Path, folders: Iterable[Path]
) -> str:
    """One day's extract and its counts. Returns ``read``, ``skipped`` or ``no_file``."""
    stats_path = out_dir / f"{day.isoformat()}.json"
    path = find_file(sources, day)
    if path is None:
        durable.require(*folders)  # a source that went away has no file for any day
        stats_path.write_text(json.dumps({"day": day.isoformat(), "file": False}) + "\n")
        (out_dir / f"{day.isoformat()}.parquet").unlink(missing_ok=True)
        return "no_file"
    if stats_path.exists():
        old = json.loads(stats_path.read_text())
        if old.get("file_bytes") == path.stat().st_size and old.get("qids") == len(qids):
            return "skipped"
    table, stats = read_day(path, qids, day)
    stats.update({"file": True, "source": path.parent.name, "qids": len(qids)})
    tmp = out_dir / f"{day.isoformat()}.parquet.part"
    pq.write_table(table, tmp, compression="zstd")
    tmp.replace(out_dir / f"{day.isoformat()}.parquet")
    stats_path.write_text(json.dumps(stats) + "\n")
    return "read"


def load(out_dir: Path, pairs: set[tuple[str, str]] | None = None) -> pa.Table:
    """Every extracted day as one table, kept to ``pairs`` of (qid, project) when given."""
    files = sorted(out_dir.glob("*.parquet"))
    tables = [pq.read_table(f) for f in files]
    table = pa.concat_tables(tables) if tables else EXTRACT_SCHEMA.empty_table()
    if pairs is not None and table.num_rows:
        keys = pc.binary_join_element_wise(table["item_id"], table["project"], "|")
        wanted = pa.array(sorted(f"{q}|{p}" for q, p in pairs))
        table = table.filter(pc.is_in(keys, value_set=wanted))
    return table


def day_stats(out_dir: Path) -> list[dict[str, Any]]:
    return [json.loads(p.read_text()) for p in sorted(out_dir.glob("*.json"))]


def coverage(
    table: pa.Table,
    pairs: set[tuple[str, str]],
    kinds: dict[str, str],
    stats: list[dict[str, Any]],
) -> dict[str, Any]:
    """Counts only: how much of the topic set the country files cover."""
    rows = table.to_pylist()
    days_with_file = [s for s in stats if s.get("file")]
    per_day: dict[date, set[tuple[str, str]]] = defaultdict(set)
    series_any: set[tuple[str, str]] = set()
    topics_any: set[str] = set()
    by_project: Counter[str] = Counter()
    by_country: Counter[str] = Counter()
    by_kind_series: dict[str, set[tuple[str, str]]] = defaultdict(set)
    countries_per_cell: dict[tuple[date, str, str], int] = Counter()
    for r in rows:
        key = (r["item_id"], r["project"])
        per_day[r["date"]].add(key)
        series_any.add(key)
        topics_any.add(r["item_id"])
        by_project[r["project"]] += 1
        by_country[r["country"]] += 1
        by_kind_series[kinds.get(r["item_id"], "?")].add(key)
        countries_per_cell[(r["date"], r["item_id"], r["project"])] += 1
    daily = [len(per_day.get(date.fromisoformat(s["day"]), ())) for s in days_with_file]
    countries = [s["countries_published"] for s in days_with_file]
    cells = sum(len(pairs) * c for c in countries)
    views = [r["views_dp"] for r in rows]
    return {
        "days": len(stats),
        "days_with_file": len(days_with_file),
        "days_without_file": [s["day"] for s in stats if not s.get("file")],
        "first_day": min((s["day"] for s in days_with_file), default=None),
        "last_day": max((s["day"] for s in days_with_file), default=None),
        "rows": len(rows),
        "series_in_set": len(pairs),
        "series_with_any_row_ever": len(series_any),
        "topics_with_any_row_ever": len(topics_any),
        "series_with_a_row_per_day": {
            "median": statistics.median(daily) if daily else None,
            "min": min(daily, default=None),
            "max": max(daily, default=None),
            "median_share": round(statistics.median(daily) / len(pairs), 4) if daily else None,
        },
        "countries_published_per_day": {
            "median": statistics.median(countries) if countries else None,
        },
        "share_of_cells_missing": round(1 - len(rows) / cells, 6) if cells else None,
        "rows_by_project_top": by_project.most_common(15),
        "rows_by_country_top": by_country.most_common(20),
        "series_with_any_row_by_kind": {k: len(v) for k, v in sorted(by_kind_series.items())},
        "max_countries_per_series_day": max(countries_per_cell.values(), default=0),
        "min_views_dp": min(views, default=None),
        "rows_at_or_below_threshold": sum(1 for v in views if v <= THRESHOLD),
        "rows_skipped_in_files": sum(s.get("rows_skipped", 0) for s in days_with_file),
    }
