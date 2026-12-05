"""The weekly update: the days after the last one fetched, for every series and Wikipedia.

Each run fetches one new window, ``<last day + 1>_<through>``, into the same layout as the
backfill (one answer per series and per Wikipedia, written once, by id): the series' views,
each Wikipedia's ``user`` totals, and the core Wikipedias' ``automated`` totals. A series of the
topic set with no answer at all yet (a topic added at a review) is fetched over the whole span.
``plan`` says what a run would do without sending anything (the job's dry run).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from cancerpulse import backfill
from cancerpulse.client import WikimediaClient

Say = Callable[[str], None]


def chain_end(windows: list[tuple[date, date]]) -> date | None:
    """The last day of the windows that follow each other from 2015-07-01 without a gap."""
    reach = backfill.START - timedelta(days=1)
    for start, end in sorted(windows):
        if start > reach + timedelta(days=1):
            break
        reach = max(reach, end)
    return None if reach < backfill.START else reach


def plan(
    raw: Path, series: list[backfill.Series], through: date, core: list[str] | None = None
) -> dict[str, Any]:
    """What a run up to ``through`` would fetch (no requests)."""
    windows = backfill.window_folders(raw, "views")
    last = chain_end(windows)
    new_series = [
        s for s in series
        if not any(backfill.views_path(raw, a, b, s.project, s.qid).exists() for a, b in windows)
    ]  # fmt: skip
    start = (last + timedelta(days=1)) if last else backfill.START
    days = max((through - start).days + 1, 0)
    known = len(series) - len(new_series)
    projects = sorted({s.project for s in series})
    return {
        "last_day": last.isoformat() if last else None,
        "window": f"{start.isoformat()}_{through.isoformat()}" if days else None,
        "days": days,
        "series": len(series),
        "series_never_fetched": len(new_series),
        "calls_views": (known if days else 0) + len(new_series),
        "calls_totals": len(projects) if days else 0,
        "calls_automated": len(core or []) if days else 0,
    }


def run(
    client: WikimediaClient,
    raw: Path,
    build: Path,
    series: list[backfill.Series],
    through: date,
    say: Say = print,
    core: list[str] | None = None,
) -> dict[str, Any]:
    """Fetch the new window (and the whole span for series never fetched); ``core``: the
    Wikipedias whose automated totals are fetched too."""
    p = plan(raw, series, through, core)
    windows = backfill.window_folders(raw, "views")
    new_series = [
        s for s in series
        if not any(backfill.views_path(raw, a, b, s.project, s.qid).exists() for a, b in windows)
    ]  # fmt: skip
    out: dict[str, Any] = {"plan": p}
    if new_series:
        prog = backfill.run_views(client, raw, new_series, backfill.START, through,
                                  build / "update" / "progress-new.json", say=say)  # fmt: skip
        out["new_series"] = {"done": prog.done, "failures": len(prog.failures)}
    if p["days"]:
        start = date.fromisoformat(p["window"].split("_")[0])
        known = [s for s in series if s not in new_series]
        projects = sorted({s.project for s in series})
        out["totals"] = backfill.run_totals(client, raw, projects, start, through, say=say)
        if core:
            out["automated"] = backfill.run_totals(client, raw, core, start, through,
                                                   "automated", say=say)  # fmt: skip
        prog = backfill.run_views(client, raw, known, start, through,
                                  build / "update" / "progress.json", say=say)  # fmt: skip
        out["views"] = {"done": prog.done, "planned": prog.planned,
                        "failures": len(prog.failures), "stopped": prog.stopped}  # fmt: skip
    return out
