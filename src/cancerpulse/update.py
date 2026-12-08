"""The weekly update: the days after the last one fetched, for every series and Wikipedia.

Each run fetches one new window, ``<last day + 1>_<through>``, into the same layout as the
backfill (one answer per series and per Wikipedia, written once, by id): the series' views,
each Wikipedia's ``user`` totals, and the core Wikipedias' ``automated`` totals. A series of the
topic set with no answer at all yet (a topic added at a review) is fetched over the whole span.
``plan`` says what a run would do without sending anything (the job's dry run).

**The day check.** The Analytics API answers a range of days with the days it has, so a call
made before a day is published looks like a call for a page nobody read that day. After its
calls a run therefore looks at all of them together (:func:`day_check`): did the last day come
back for every call, for none, or for some? On none or some it writes one record next to the raw
answers (``unpublished/<window>.json``: the last day that did come back for every call), and
from then on the window counts only up to that day: the next run asks for the later days again,
and no table can be built with a zero for them. No raw answer is changed.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from cancerpulse import backfill, durable
from cancerpulse.client import WikimediaClient

Say = Callable[[str], None]
PathOf = Callable[[date, date], Path]

#: The day check (:func:`day_check`). A call is judged only when its series had at least this
#: many views the day before. Most series here are small, and the API lists a small page on one
#: day and leaves it out on the next: judged by every call that listed the day before, 77 to
#: 644 calls of a usual run lack the day, up to 7 of them in a row, and the share moves by up to
#: 6 points from one day to the next. The numbers beside each threshold were measured on this
#: project's own stored answers, each of the 704 days from 2025-01-03 to 2026-12-07 taken as a
#: run's last day, in the update's call order: 519 to 1,588 of the 5,892 calls are judged, and
#: at most 3 of them lack the day.
DAY_CHECK_MIN_VIEWS = 20
#: A run got the day "for every call" when, among the judged calls, the share that returned the
#: day is at most this far under the same share one day back (measured: at most 0.0032 under),
DAY_CHECK_OVERALL_MARGIN = 0.05
#: each tenth of the run, in the order the calls were made, is at most this far under its own
#: share one day back (measured: at most 0.023 under),
DAY_CHECK_TENTH_MARGIN = 0.10
#: a share being judged only over at least this many judged calls (measured: 23 or more in every
#: tenth),
DAY_CHECK_MIN_CALLS = 20
#: and no more than this many judged calls in a row lack the day (measured: none on 684 days and
#: one on 20 days). A run that starts before the day is published is caught from the sixth
#: judged call on, which was between the 20th and the 43rd call of the run.
DAY_CHECK_MAX_STREAK = 5
#: The exit code of ``cancerpulse update`` when the last day did not come back for every call:
#: 75, the usual code for "it may work later, try again".
EXIT_DAY_NOT_PUBLISHED = 75

#: The three kinds of calls a run makes, each judged on its own: the name, the raw folder its
#: windows are in, and the words for its calls.
GROUPS = (
    ("views", "views", "series"),
    ("totals", "totals", "Wikipedias' totals"),
    ("automated", "totals", "automated totals"),
)


def chain_end(windows: list[tuple[date, date]], cover: backfill.Cover | None = None) -> date | None:
    """The last day of the windows that follow each other from 2015-07-01 without a gap. A
    window in ``cover`` (:func:`backfill.window_cover`) reaches only its published day."""
    cover = cover or {}
    reach = backfill.START - timedelta(days=1)
    for start, end in sorted(windows):
        if start > reach + timedelta(days=1):
            break
        reach = max(reach, min(end, cover.get((start, end), end)))
    return None if reach < backfill.START else reach


def plan(
    raw: Path, series: list[backfill.Series], through: date, core: list[str] | None = None
) -> dict[str, Any]:
    """What a run up to ``through`` would fetch (no requests)."""
    windows = backfill.window_folders(raw, "views")
    last = chain_end(windows, backfill.window_cover(raw))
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


def day_check(calls: Sequence[Mapping[date, int]], day: date) -> dict[str, Any]:
    """Say whether a run's calls got ``day``. ``calls``: each call's views by day (the days the
    API listed), in the order the calls were made.

    A page nobody reached on a day has no row for it, so one call without ``day`` says nothing.
    Each call is checked against its own day before: a call is *judged* when it has
    ``DAY_CHECK_MIN_VIEWS`` or more views the day before, and it *returned* ``day`` when its
    answer lists that day, with or without views (the API lists a day with 0 views when only
    traffic it classes as automated reached the page). The tests are the share of the judged
    calls that returned ``day``, against the same share one day back (the day before, among the
    calls with that many views two days before), over the whole run and over each tenth of it,
    and the longest run of judged calls in a row without ``day``. The verdict is

    - ``"none"``: no call at all returned ``day`` (the API had not published it);
    - ``"every"``: the shares and the streak are within the ``DAY_CHECK_*`` margins;
    - ``"some"``: anything else. The API was publishing ``day`` while the run was going on, so
      the calls made before it was there read ``day`` as a day without views;
    - ``"no calls"``: there was no call to judge.

    Nothing is read or written here. ``failed`` names the tests that did not pass.
    """
    before, two_before = day - timedelta(days=1), day - timedelta(days=2)
    n = len(calls)
    judged = [v.get(before, -1) >= DAY_CHECK_MIN_VIEWS for v in calls]
    has = [day in v for v in calls]
    back = [v.get(two_before, -1) >= DAY_CHECK_MIN_VIEWS for v in calls]
    back_has = [before in v for v in calls]

    def shares(lo: int, hi: int) -> tuple[int, int, float | None, float | None]:
        """Judged calls, those of them with ``day``, and the two shares."""
        had = sum(judged[lo:hi])
        got = sum(1 for i in range(lo, hi) if judged[i] and has[i])
        b_had = sum(back[lo:hi])
        b_got = sum(1 for i in range(lo, hi) if back[i] and back_has[i])
        return had, got, (got / had if had else None), (b_got / b_had if b_had else None)

    had, got, share, a_day_back = shares(0, n)
    streak = longest = 0
    for i in range(n):
        if judged[i]:
            streak = 0 if has[i] else streak + 1
            longest = max(longest, streak)
    failed: list[str] = []
    if (
        had >= DAY_CHECK_MIN_CALLS
        and share is not None
        and a_day_back is not None
        and share < a_day_back - DAY_CHECK_OVERALL_MARGIN
    ):
        failed.append("the whole run")
    lowest: dict[str, Any] | None = None
    for q in range(10):
        t_had, t_got, t_share, t_back = shares(q * n // 10, (q + 1) * n // 10)
        if t_had < DAY_CHECK_MIN_CALLS or t_share is None or t_back is None:
            continue
        gap = t_back - t_share
        if lowest is None or gap > lowest["under"]:
            lowest = {
                "tenth": q + 1,
                "calls_judged": t_had,
                "of_them_with_the_day": t_got,
                "share": round(t_share, 4),
                "share_a_day_back": round(t_back, 4),
                "under": round(gap, 4),
            }
        if t_share < t_back - DAY_CHECK_TENTH_MARGIN:
            failed.append(f"tenth {q + 1}")
    if longest > DAY_CHECK_MAX_STREAK:
        failed.append("calls in a row without the day")
    with_day = [i for i in range(n) if has[i]]
    if not n:
        verdict = "no calls"
    elif not with_day:
        verdict = "none"
    else:
        verdict = "some" if failed else "every"
    return {
        "day": day.isoformat(),
        "verdict": verdict,
        "calls": n,
        "calls_with_the_day": len(with_day),
        "first_call_with_the_day": with_day[0] if with_day else None,
        "calls_judged": had,
        "of_them_with_the_day": got,
        "share": None if share is None else round(share, 4),
        "share_a_day_back": None if a_day_back is None else round(a_day_back, 4),
        "longest_streak_without_the_day": longest,
        "lowest_tenth": lowest,
        "failed": failed if verdict == "some" else [],
    }


def recent_views(
    windows: list[tuple[date, date]], cover: backfill.Cover, path_of: PathOf, since: date
) -> dict[date, int]:
    """One series' (or one Wikipedia's) views on the days from ``since`` on, from the windows
    that reach them. A later window overrides an earlier one; a window in ``cover`` counts only
    up to its published day."""
    values: dict[date, int] = {}
    for start, end in windows:
        last = min(end, cover.get((start, end), end))
        if last < max(start, since):
            continue
        path = path_of(start, end)
        if not path.exists():
            continue
        for d in [d for d in values if start <= d <= last]:
            del values[d]
        listed = backfill.series_values(backfill.read_record(path))
        values.update({d: v for d, v in listed.items() if since <= d <= last})
    return values


def overall(groups: Mapping[str, Mapping[str, Any]]) -> str:
    """One verdict for the run: ``every`` when every kind of call got the day, ``none`` when no
    kind got it at all, ``some`` otherwise (``no calls`` when nothing was asked)."""
    verdicts = [g["verdict"] for g in groups.values() if g["verdict"] != "no calls"]
    if not verdicts:
        return "no calls"
    if all(v == "every" for v in verdicts):
        return "every"
    return "none" if all(v == "none" for v in verdicts) else "some"


def came_back(calls: Mapping[str, Sequence[Mapping[date, int]]], day: date) -> bool:
    """``day`` came back for every kind of call."""
    return overall({name: day_check(found, day) for name, found in calls.items()}) == "every"


def window_check(
    raw: Path, asked: Mapping[str, Sequence[tuple[PathOf, date]]], start: date, through: date
) -> dict[str, Any]:
    """The day check of one run, with no request: did ``through`` come back for every call?

    ``asked``: for each kind of call (:data:`GROUPS`), each call in the order it was made, as
    the path of its answer in a window and the first day it asked for; a call whose answer is
    not stored is left out. ``published_through`` is the last day that came back for every
    kind: ``through`` itself, or, stepping back inside the window, an earlier day (the day
    before ``start`` when no day of the window did)."""
    cover = backfill.window_cover(raw)
    windows = {folder: backfill.window_folders(raw, folder) for _, folder, _ in GROUPS}

    def load(since: date) -> dict[str, list[dict[date, int]]]:
        return {
            name: [
                recent_views(windows[folder], cover, path_of, since)
                for path_of, first in asked.get(name, [])
                if path_of(first, through).exists()
            ]
            for name, folder, _ in GROUPS
        }

    two_days = timedelta(days=2)
    calls = load(through - two_days)
    groups = {name: day_check(found, through) for name, found in calls.items()}
    verdict = overall(groups)
    published = through
    if verdict in ("none", "some"):
        calls = load(start - two_days)  # the days before the window come from earlier windows
        published = through - timedelta(days=1)
        while published >= start and not came_back(calls, published):
            published -= timedelta(days=1)
    return {
        "day": through.isoformat(),
        "window": backfill.window(start, through),
        "verdict": verdict,
        "published_through": published.isoformat(),
        "groups": groups,
    }


def record_unpublished(raw: Path, start: date, through: date, check: Mapping[str, Any]) -> Path:
    """Write, once, that the window ``start`` to ``through`` was fetched before the API had
    published its last days (:func:`backfill.window_cover` reads it). Returns its path."""
    path = backfill.unpublished_path(raw, start, through)
    if path.exists():
        return path
    record = {
        "window": backfill.window(start, through),
        "asked_through": through.isoformat(),
        "published_through": check["published_through"],
        "verdict": check["verdict"],
        "checked": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "thresholds": {
            "min_views_the_day_before": DAY_CHECK_MIN_VIEWS,
            "overall_margin": DAY_CHECK_OVERALL_MARGIN,
            "tenth_margin": DAY_CHECK_TENTH_MARGIN,
            "min_calls": DAY_CHECK_MIN_CALLS,
            "max_streak": DAY_CHECK_MAX_STREAK,
        },
        "groups": check["groups"],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
    durable.publish(tmp, path, read_only=True)
    return path


def day_check_line(check: Mapping[str, Any]) -> str:
    """The check in one line of counts, for the log."""
    day, verdict = check["day"], check["verdict"]
    if verdict == "asked before":
        return (
            f"day check: the window {check['window']} was asked before, too early; no request "
            f"was sent; the answers count as fetched through {check['published_through']}"
        )
    if verdict == "no calls":
        return f"day check: no stored answer asked for {day}"
    counts = ", ".join(
        f"{g['of_them_with_the_day']:,} of {g['calls_judged']:,} {words}"
        for name, _, words in GROUPS
        if (g := check["groups"].get(name)) and g["calls"]
    )
    head = {"every": "every call", "none": "no call", "some": "some calls only"}[verdict]
    line = (
        f"day check: {day} came back for {head} (of the calls with {DAY_CHECK_MIN_VIEWS} or "
        f"more views the day before: {counts})"
    )
    if verdict != "every":
        line += f"; the answers count as fetched through {check['published_through']}"
    return line


def not_published_message(check: Mapping[str, Any]) -> str:
    """What happened and what to do, in plain words and counts."""
    day, window, published = check["day"], check["window"], check["published_through"]
    again = (date.fromisoformat(published) + timedelta(days=1)).isoformat()
    record = f"data/raw/{backfill.UNPUBLISHED}/{window}.json"
    if check["verdict"] == "asked before":
        return (
            f"The window {window} was asked before, when Wikimedia had not published its last "
            f"days ({record}), and a stored answer is never fetched again. No request was sent "
            f"and no table should be built. A run through a later day asks for the days from "
            f"{again} again."
        )

    def percent(share: float | None) -> str:
        return "unknown" if share is None else f"{100 * share:.1f}%"

    lines = [
        f"Wikimedia had not published {day} when this run asked for it: no call returned it."
        if check["verdict"] == "none"
        else f"Wikimedia was publishing {day} while this run was going on: some calls returned "
        "it and others did not."
    ]
    for name, _, words in GROUPS:
        g = check["groups"].get(name)
        if not g or not g["calls"]:
            continue
        line = (
            f"Of the {g['calls_judged']:,} {words} with {DAY_CHECK_MIN_VIEWS} or more views the "
            f"day before, {g['of_them_with_the_day']:,} returned {day} ({percent(g['share'])}; "
            f"one day back: {percent(g['share_a_day_back'])}); most in a row without it: "
            f"{g['longest_streak_without_the_day']:,} (at most {DAY_CHECK_MAX_STREAK} pass)."
        )
        if g["failed"]:
            line += f" Not passed: {', '.join(g['failed'])}."
        lines.append(line)
    lines.append(
        f"No table should be built. The answers stay as they were stored and count as fetched "
        f"through {published} only ({record}), so {day} cannot become a day of zeros. Run the "
        f"update again later: it asks for the days from {again} again."
    )
    return " ".join(lines)


def run(
    client: WikimediaClient,
    raw: Path,
    build: Path,
    series: list[backfill.Series],
    through: date,
    say: Say = print,
    core: list[str] | None = None,
) -> dict[str, Any]:
    """Fetch the new window (and the whole span for series never fetched), then check that its
    last day came back (``day_check`` in the result; see :func:`window_check`). ``core``: the
    Wikipedias whose automated totals are fetched too."""
    p = plan(raw, series, through, core)
    out: dict[str, Any] = {"plan": p}
    start = date.fromisoformat(p["window"].split("_")[0]) if p["days"] else None
    before = backfill.window_cover(raw).get((start, through)) if start else None
    if start and before is not None:
        # The same window was asked before, too early. Its answers are stored and are never
        # fetched again, so there is nothing to send: a run through a later day asks again.
        out["day_check"] = {
            "day": through.isoformat(),
            "window": p["window"],
            "verdict": "asked before",
            "published_through": before.isoformat(),
            "groups": {},
        }
        say(day_check_line(out["day_check"]))
        return out
    windows = backfill.window_folders(raw, "views")
    new_series = [
        s for s in series
        if not any(backfill.views_path(raw, a, b, s.project, s.qid).exists() for a, b in windows)
    ]  # fmt: skip
    if new_series:
        prog = backfill.run_views(client, raw, new_series, backfill.START, through,
                                  build / "update" / "progress-new.json", say=say)  # fmt: skip
        out["new_series"] = {"done": prog.done, "failures": len(prog.failures)}
    if start:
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

        def views_of(s: backfill.Series) -> PathOf:
            return lambda a, b: backfill.views_path(raw, a, b, s.project, s.qid)

        def totals_of(project: str, agent: str) -> PathOf:
            return lambda a, b: backfill.totals_path(raw, a, b, project, agent)

        check = window_check(
            raw,
            {
                "views": [(views_of(s), backfill.START) for s in new_series]
                + [(views_of(s), start) for s in known],
                "totals": [(totals_of(project, backfill.AGENT), start) for project in projects],
                "automated": [(totals_of(project, "automated"), start) for project in core or []],
            },
            start,
            through,
        )
        if check["verdict"] in ("none", "some"):
            # Every window this run wrote into: its own, and the whole span of the new series.
            record_unpublished(raw, start, through, check)
            if new_series:
                record_unpublished(raw, backfill.START, through, check)
        out["day_check"] = check
        say(day_check_line(check))
    return out
