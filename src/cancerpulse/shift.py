"""Steps in daily views around a date, such as a change in how Wikimedia classifies traffic.

For a day D, the step is the median of the ``window`` days from D on divided by the median of
the ``window`` days before D (28 days: four of each weekday on both sides). The same ratio a
year earlier, around the same calendar day, shows how much of it is the season. A ratio is
reported for the ``user`` agent (people) and, where fetched, the ``automated`` agent; a
reclassification moves views from one to the other, so the two move in opposite directions.

Wikimedia's statement (wikitech, "KAPOW (bot detection system)", read 2026-12-04): a new bot
detection system went live on 2026-10-26 and was applied backwards to the daily public datasets
from 2026-06-20 on, "changes will show on Superset, AQS, Wikistats, Pageviews tool"; Phabricator
T442233 lists the per-article and per-project daily loads as backfilled for June to October.
"""

from __future__ import annotations

import statistics
from collections.abc import Iterable, Mapping
from datetime import date, timedelta
from typing import Any

WINDOW = 28


def window_median(values: Mapping[date, int], first: date, days: int) -> float | None:
    got = [values[first + timedelta(days=i)] for i in range(days)
           if first + timedelta(days=i) in values]  # fmt: skip
    return statistics.median(got) if len(got) == days else None


def step(values: Mapping[date, int], day: date, window: int = WINDOW) -> float | None:
    """Median of the ``window`` days from ``day`` over the median of the ``window`` days before
    it; None when a window is incomplete or the median before is zero."""
    before = window_median(values, day - timedelta(days=window), window)
    after = window_median(values, day, window)
    if before is None or after is None or before == 0:
        return None
    return after / before


def year_before(day: date) -> date:
    try:
        return day.replace(year=day.year - 1)
    except ValueError:  # 29 February
        return day.replace(year=day.year - 1, day=28)


def summed(series: Iterable[Mapping[date, int]]) -> dict[date, int]:
    out: dict[date, int] = {}
    for s in series:
        for d, v in s.items():
            out[d] = out.get(d, 0) + v
    return out


def measure(
    user: Mapping[str, Mapping[date, int]],
    automated: Mapping[str, Mapping[date, int]],
    day: date,
    window: int = WINDOW,
) -> dict[str, Any]:
    """Per Wikipedia and for their sum: the step at ``day`` and the same a year before."""

    def ratios(values: Mapping[date, int]) -> dict[str, float | None]:
        now, then = step(values, day, window), step(values, year_before(day), window)
        r = {"step": _round(now), "step_year_before": _round(then)}
        r["step_net_of_season"] = _round(now / then) if now and then else None
        return r

    per = {}
    for project in sorted(user):
        row = {"user": ratios(user[project])}
        if project in automated:
            row["automated"] = ratios(automated[project])
            share_before = _share(
                user[project], automated[project], day - timedelta(window), window
            )
            share_after = _share(user[project], automated[project], day, window)
            row["automated_share"] = {"before": share_before, "after": share_after}
        per[project] = row
    both = [p for p in user if p in automated]
    sum_user = summed(user[p] for p in both)
    sum_auto = summed(automated[p] for p in both)
    nets = [per[p]["user"]["step_net_of_season"] for p in both]
    nets = [n for n in nets if n is not None]
    return {
        "day": day.isoformat(),
        "window_days": window,
        "wikipedias": len(per),
        "sum_of_wikipedias_with_both_agents": {
            "wikipedias": len(both),
            "user": ratios(sum_user),
            "automated": ratios(sum_auto),
            "automated_share": {
                "before": _share(sum_user, sum_auto, day - timedelta(window), window),
                "after": _share(sum_user, sum_auto, day, window),
            },
        },
        "user_step_net_of_season_median": _round(statistics.median(nets)) if nets else None,
        "user_step_net_of_season_below_0_95": sum(1 for n in nets if n < 0.95),
        "per_wikipedia": per,
    }


def _share(
    user: Mapping[date, int], automated: Mapping[date, int], first: date, days: int
) -> float | None:
    u = sum(user.get(first + timedelta(i), 0) for i in range(days))
    a = sum(automated.get(first + timedelta(i), 0) for i in range(days))
    return round(a / (u + a), 4) if u + a else None


def _round(x: float | None) -> float | None:
    return round(x, 4) if x is not None else None
