"""The weekly update: the days after the last one stored, for every series and Wikipedia.

**One rule for every call.** Each call asks from the day after its own last stored day
(:func:`stored_through`) to the run's last day, and its answer is written once, by id, into the
window ``<first day>_<through>`` in the backfill's layout. The calls are the series' views, each
Wikipedia's ``user`` totals, the core Wikipedias' ``automated`` totals, and the views of each
old title of a renamed series (the renames file's joins), which the tables add to the series. A
call with no answer at all yet (a series added at a review) asks for the whole span. So in a
usual week every call asks for the same window; an old title last fetched by the backfill is
caught up from the day after it; and after a run that a cap stopped, the calls that were stored
ask only for the new days and the others from where their own answers stop. ``plan`` says what a
run would do without sending anything (the job's dry run).

**The day check.** The Analytics API answers a range of days with the days it has, so a call
made before a day is published looks like a call for a page nobody read that day. After its
calls a run therefore looks at all of them together (:func:`day_check`): did the last day come
back for every call, for none, or for some? On none or some it writes one record next to the raw
answers for each window it wrote into (``unpublished/<window>.json``: the last day that did come
back for every call), and from then on those windows count only up to that day: the next run
asks for the later days again, and no table can be built with a zero for them. No raw answer is
changed.

**Old titles are not judged by the day check.** A call is judged when it had 20 or more views
the day before, and no old title has that many (they are redirects with a few readers a day).
They are asked last, after every series, and a day that is published stays published: when the
series' calls all returned the day, it was out before the first old title was asked. When they
did not, the old titles' window is recorded with the others.

**When the store goes away during a run** (the drive was disconnected), the run stops at once, in
whichever kind of call it is: no request is made for an answer that cannot be saved
(:class:`cancerpulse.durable.StoreGone`). What was stored before counts, each answer for its own
call, and the next start asks only the rest. The day check is then not made, because there is
nothing to read.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, TypeVar

from cancerpulse import backfill, durable, lock, renames
from cancerpulse.client import WikimediaClient

Say = Callable[[str], None]
PathOf = Callable[[date, date], Path]
T = TypeVar("T")
ONE_DAY = timedelta(days=1)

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


def stored_through(
    windows: list[tuple[date, date]], cover: backfill.Cover, path_of: PathOf
) -> date | None:
    """The last day one call's own stored answers reach: :func:`chain_end` over the windows that
    hold an answer for it. ``None`` when it was never fetched. A window is a folder that may
    hold answers for some calls only (a run a cap stopped, or the old titles' catch-up), so the
    folders alone never say what is stored for a call."""
    return chain_end([w for w in windows if path_of(*w).exists()], cover)


@dataclass(frozen=True)
class OldTitle:
    """An old title of a renamed series (a join of the renames file). Its views are fetched
    like the series' and added to it by the tables."""

    qid: str
    project: str
    title: str


@dataclass
class Asks:
    """What a run would ask: every call with the first day it asks for (the day after its own
    last stored day). A call stored through the run's last day is not in it."""

    new: list[backfill.Series] = field(default_factory=list)  # never fetched: the whole span
    views: list[tuple[backfill.Series, date]] = field(default_factory=list)
    totals: list[tuple[str, date]] = field(default_factory=list)
    automated: list[tuple[str, date]] = field(default_factory=list)
    old: list[tuple[OldTitle, date]] = field(default_factory=list)
    #: The last day every series and total fetched before is stored through (old titles aside).
    last_day: date | None = None
    old_titles: int = 0

    def firsts(self) -> list[date]:
        """The first day of every call, in no order: one window each with the run's last day."""
        return [backfill.START] * len(self.new) + [
            first for _, first in [*self.views, *self.totals, *self.automated, *self.old]
        ]


def asks(
    raw: Path,
    series: list[backfill.Series],
    through: date,
    core: list[str] | None = None,
    old_titles: Iterable[OldTitle] = (),
) -> Asks:
    """Every call a run up to ``through`` would make, each from its own first day (no request)."""
    cover = backfill.window_cover(raw)
    view_windows = backfill.window_folders(raw, "views")
    total_windows = backfill.window_folders(raw, "totals")
    out = Asks()
    reached: list[date] = []
    for s in series:
        last = stored_through(
            view_windows, cover,
            lambda a, b, s=s: backfill.views_path(raw, a, b, s.project, s.qid),
        )  # fmt: skip
        if last is None:
            out.new.append(s)
            continue
        reached.append(last)
        if last < through:
            out.views.append((s, last + ONE_DAY))
    for agent, names, found in (
        (backfill.AGENT, sorted({s.project for s in series}), out.totals),
        ("automated", list(core or []), out.automated),
    ):
        for project in names:
            last = stored_through(
                total_windows, cover,
                lambda a, b, p=project, g=agent: backfill.totals_path(raw, a, b, p, g),
            )  # fmt: skip
            if last is None:
                found.append((project, backfill.START))
                continue
            reached.append(last)
            if last < through:
                found.append((project, last + ONE_DAY))
    for o in old_titles:
        out.old_titles += 1
        last = stored_through(
            view_windows, cover,
            lambda a, b, o=o: backfill.old_title_path(raw, a, b, o.project, o.qid, o.title),
        )  # fmt: skip
        first = backfill.START if last is None else last + ONE_DAY
        if first <= through:
            out.old.append((o, first))
    out.last_day = min(reached) if reached else None
    return out


def summary(a: Asks, series: int, through: date) -> dict[str, Any]:
    """The plan in counts: the calls of each kind, the windows they go to and the total."""
    start = (a.last_day + ONE_DAY) if a.last_day else backfill.START
    days = max((through - start).days + 1, 0)
    windows = Counter(backfill.window(first, through) for first in a.firsts())
    old_from = min((first for _, first in a.old), default=None)
    return {
        "last_day": a.last_day.isoformat() if a.last_day else None,
        "window": f"{start.isoformat()}_{through.isoformat()}" if days else None,
        "days": days,
        "series": series,
        "series_never_fetched": len(a.new),
        "calls_views": len(a.views) + len(a.new),
        "calls_totals": len(a.totals),
        "calls_automated": len(a.automated),
        "old_titles": a.old_titles,
        "calls_old_titles": len(a.old),
        "old_titles_from": old_from.isoformat() if old_from else None,
        "calls": sum(windows.values()),
        "windows": dict(sorted(windows.items())),
    }


def plan(
    raw: Path,
    series: list[backfill.Series],
    through: date,
    core: list[str] | None = None,
    old_titles: Iterable[OldTitle] = (),
) -> dict[str, Any]:
    """What a run up to ``through`` would fetch (no requests). ``last_day``: the last day every
    series and total fetched before is stored through; ``window``: from the day after it to
    ``through``. ``windows`` counts the calls of each window: more than one when some calls
    start earlier (old titles being caught up, or the calls a stopped run left)."""
    return summary(asks(raw, series, through, core, old_titles), len(series), through)


def by_first(pairs: Sequence[tuple[T, date]]) -> list[tuple[date, list[T]]]:
    """Calls grouped by the first day they ask for, the earliest first; each group in order."""
    groups: dict[date, list[T]] = {}
    for item, first in pairs:
        groups.setdefault(first, []).append(item)
    return sorted(groups.items())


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


#: What the next start does after the store went away: in the run's summary and its message.
NEXT_START = (
    "the next start asks only the rest, each call from the day after its own last stored day"
)


def store_gone(stopped: str) -> bool:
    """A run's ``stopped`` says that the store could not be written, alone or with another
    reason."""
    return str(durable.StoreGone()) in stopped


def stopped_message(stopped: str) -> str:
    """What a run that could not make every call leaves behind, in plain words."""
    if store_gone(stopped):
        return (
            f"The store could not be written, so the update stopped there ({stopped}) No table "
            "should be built. The answers stored before count, each for its own call: once the "
            f"store is back, {NEXT_START}."
        )
    return (
        f"The update stopped before every call was made ({stopped}) No table should be built. "
        "The answers stored so far count, each for its own call: the next run asks every call "
        "from the day after its own last stored day, so nothing is skipped and nothing stored is "
        "asked again."
    )


def failed_message(failed: int) -> str:
    """What a run whose calls did not all succeed leaves behind, in plain words."""
    calls = "1 call" if failed == 1 else f"{failed:,} calls"
    return (
        f"{calls} failed (each is named above by its ids, with the HTTP status or the kind of "
        "error). No table should be built: the tables need every call's answer. The next run "
        "asks a failed call again, from the day after its own last stored day."
    )


def run_old_titles(
    client: WikimediaClient,
    raw: Path,
    asked: Sequence[tuple[OldTitle, date]],
    through: date,
    say: Say = print,
    pause: Callable[[], Any] = lock.wait_out_quiet_window,
) -> dict[str, Any]:
    """Each old title's views from its own first day to ``through``, one call each, stored as
    the backfill stores them (:func:`renames.fetch_old_title`). Stops cleanly on a cap, on a
    refusal and when the store's folder is no longer there; one bad answer does not stop the
    others. The lines hold ids and counts, never a title."""
    tally: Counter[str] = Counter()
    failures, stopped = 0, ""
    try:
        for o, first in asked:
            pause()
            durable.require(raw)
            try:
                outcome = renames.fetch_old_title(client, raw, o.project, o.qid, o.title, first,
                                                  through)  # fmt: skip
            except backfill.STOPS:
                raise
            except Exception as exc:  # one bad answer must not stop the run
                durable.require(raw)  # but a store that has gone must
                failures += 1
                say(f"old title of {o.project} {o.qid}: {backfill.error_words(exc)}")
                continue
            tally[outcome] += 1
    except backfill.STOPS as exc:
        stopped = f"{type(exc).__name__}: {exc}"
        at = sum(tally.values()) + failures
        say(f"old titles: stopped at {at:,} of {len(asked):,}: {exc}")
    say(f"old titles: {dict(sorted(tally.items()))}")
    return {"done": sum(tally.values()), "planned": len(asked), "failures": failures,
            "stopped": stopped, "statuses": dict(sorted(tally.items()))}  # fmt: skip


def run(
    client: WikimediaClient,
    raw: Path,
    build: Path,
    series: list[backfill.Series],
    through: date,
    say: Say = print,
    core: list[str] | None = None,
    old_titles: Iterable[OldTitle] = (),
) -> dict[str, Any]:
    """Make every call of :func:`asks`, each from its own first day, then check that the last
    day came back (``day_check`` in the result; see :func:`window_check`).

    The order: the series never fetched (the whole span), each Wikipedia's totals, the core
    Wikipedias' automated totals (``core``), the series, and last the old titles. A cap, a
    refusal or a store that has gone ends the calls there (``stopped`` in the result): what is
    stored stays and counts for its own call, and the next run asks the rest."""
    a = asks(raw, series, through, core, old_titles)
    out: dict[str, Any] = {"plan": summary(a, len(series), through)}
    cover = backfill.window_cover(raw)
    before = sorted(first for first in set(a.firsts()) if (first, through) in cover)
    if before:
        # The same window was asked before, too early. Its answers are stored and are never
        # fetched again, so there is nothing to send: a run through a later day asks again.
        first = before[-1]
        out["day_check"] = {
            "day": through.isoformat(),
            "window": backfill.window(first, through),
            "verdict": "asked before",
            "published_through": cover[(first, through)].isoformat(),
            "groups": {},
        }
        say(day_check_line(out["day_check"]))
        return out
    updates = build / "update"
    written: set[date] = set()  # the first day of every window this run wrote into
    stopped = ""
    if a.new:
        written.add(backfill.START)
        prog = backfill.run_views(client, raw, a.new, backfill.START, through,
                                  updates / "progress-new.json", say=say)  # fmt: skip
        out["new_series"] = {"done": prog.done, "failures": len(prog.failures)}
        stopped = prog.stopped
    for name, agent, asked in (
        ("totals", backfill.AGENT, a.totals),
        ("automated", "automated", a.automated),
    ):
        if stopped or not asked:
            continue
        tally: Counter[str] = Counter()
        try:
            for first, projects in by_first(asked):
                written.add(first)
                tally.update(backfill.run_totals(client, raw, projects, first, through, agent,
                                                 say=say))  # fmt: skip
        except backfill.STOPS as exc:
            stopped = f"{type(exc).__name__}: {exc}"
            say(f"{name}: stopped: {exc}")
        out[name] = dict(tally)
    if a.views and not stopped:
        groups = by_first(a.views)
        views = {"done": 0, "planned": len(a.views), "failures": 0, "stopped": "",
                 "windows": len(groups)}  # fmt: skip
        for first, group in groups:
            written.add(first)
            # The usual window's progress is progress.json; an earlier start (the calls a
            # stopped run left) gets a file of its own.
            name = "progress.json" if first == groups[-1][0] else f"progress-from-{first}.json"
            prog = backfill.run_views(client, raw, group, first, through, updates / name, say=say)
            views["done"] += prog.done
            views["failures"] += len(prog.failures)
            if prog.stopped:
                views["stopped"] = stopped = prog.stopped
                break
        out["views"] = views
    if a.old and not stopped:
        written.update(first for _, first in a.old)
        out["old_titles"] = run_old_titles(client, raw, a.old, through, say)
        stopped = out["old_titles"]["stopped"]
    gone = not durable.there(raw)
    if gone and not store_gone(stopped):
        # It went after the last call, or together with the network: say so too.
        exc = durable.StoreGone()
        stopped = f"{stopped} Also: {exc}" if stopped else f"{type(exc).__name__}: {exc}"
    if stopped:
        out["stopped"] = stopped
        if store_gone(stopped):
            out["next_start"] = NEXT_START
    if gone:
        # Nothing can be read back: a check would find no answer and have nothing to say.
        say("day check: not made, the store cannot be read")
    elif a.views or a.totals or a.automated:

        def views_of(s: backfill.Series) -> PathOf:
            return lambda a, b: backfill.views_path(raw, a, b, s.project, s.qid)

        def totals_of(project: str, agent: str) -> PathOf:
            return lambda a, b: backfill.totals_path(raw, a, b, project, agent)

        # The run's own window starts at the latest first day; a call that starts earlier is
        # catching up on days that earlier runs asked the other calls for, and checked.
        start = max(first for _, first in [*a.views, *a.totals, *a.automated])
        check = window_check(
            raw,
            {
                "views": [(views_of(s), backfill.START) for s in a.new]
                + [(views_of(s), first) for s, first in a.views],
                "totals": [(totals_of(p, backfill.AGENT), first) for p, first in a.totals],
                "automated": [(totals_of(p, "automated"), first) for p, first in a.automated],
            },
            start,
            through,
        )
        if check["verdict"] in ("none", "some"):
            # Every window this run wrote into: the series', the whole span of a new series,
            # an earlier start, and the old titles' (they are not judged; they follow the run).
            for first in sorted(written):
                record_unpublished(raw, first, through, check)
        out["day_check"] = check
        say(day_check_line(check))
    return out
