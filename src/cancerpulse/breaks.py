"""Known breaks: the days Wikimedia changed how it tells people from automated traffic, and the
step each core Wikipedia shows at them.

``known_breaks.csv`` in the pack has one row per date and core Wikipedia. Each row holds what
changed, with its sources, and the step in two series around the date: the Wikipedia's total
``user`` views, and the sum of this dataset's articles in that Wikipedia. A step is the median
daily views of the 28 days from the date over the 28 days before (``cancerpulse shift``). Net
of season, it is divided by the same step a year earlier. The numbers come from the
``shift_<date>.json`` files that ``cancerpulse shift --series`` writes; nothing here sends a
request.
"""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

KAPOW = "https://wikitech.wikimedia.org/wiki/KAPOW_(bot_detection_system)"
T442233 = "https://phabricator.wikimedia.org/T442233"
DIFF = (
    "https://diff.wikimedia.org/2026/11/19/"
    "the-new-era-of-wikimedia-traffic-thinking-beyond-pageviews/"
)

#: The dates, what changed, and where Wikimedia says so.
DATES: dict[str, tuple[str, tuple[str, ...]]] = {
    "2025-03-15": (
        "Mid-March 2025, for Wikimedia's improvements to bot detection of March 2025 (no exact "
        "day is published): traffic counted as human before was reclassified as automated.",
        (DIFF,),
    ),
    "2026-06-20": (
        "The first day of Wikimedia's re-processing of past days with KAPOW, its new bot "
        "detection: the public daily data from this day on, per-article and per-project counts "
        "included, use the new classification.",
        (KAPOW, T442233, DIFF),
    ),
    "2026-10-26": (
        "KAPOW, Wikimedia's new bot detection system, was deployed.",
        (KAPOW, T442233, DIFF),
    ),
}

COLUMNS: list[tuple[str, str]] = [
    ("date", "The day of the change (YYYY-MM-DD)."),
    ("change", "What Wikimedia changed, in short."),
    ("sources", "Wikimedia's pages that describe the change, '|'-separated."),
    ("project", "The core Wikipedia."),
    ("totals_step", "The Wikipedia's total user views: median of the 28 days from the date over "
     "the median of the 28 days before."),
    ("totals_step_year_before", "The same step a year earlier (season)."),
    ("totals_step_net_of_season", "totals_step divided by totals_step_year_before."),
    ("topic_series_step", "The same step for the sum of this dataset's articles in the "
     "Wikipedia."),
    ("topic_series_step_year_before", "The same step a year earlier."),
    ("topic_series_step_net_of_season",
     "topic_series_step divided by topic_series_step_year_before."),
    ("automated_share_before", "The share of the Wikipedia's views the API classes as "
     "automated, in the 28 days before."),
    ("automated_share_after", "The same share in the 28 days from the date."),
]  # fmt: skip


def rows(build: Path) -> list[dict[str, Any]]:
    """One row per date and core Wikipedia, from ``build/shift_<date>.json``."""
    out = []
    for day, (change, sources) in DATES.items():
        path = build / f"shift_{day}.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        topics = data.get("topic_series_sum", {}).get("per_wikipedia")
        if topics is None:
            raise ValueError(f"{path.name} has no topic series: run cancerpulse shift --series")
        for project in sorted(data["per_wikipedia"]):
            w = data["per_wikipedia"][project]
            t = topics.get(project, {}).get("user", {})
            share = w.get("automated_share", {})
            out.append({
                "date": day, "change": change, "sources": "|".join(sources),
                "project": project,
                "totals_step": w["user"]["step"],
                "totals_step_year_before": w["user"]["step_year_before"],
                "totals_step_net_of_season": w["user"]["step_net_of_season"],
                "topic_series_step": t.get("step"),
                "topic_series_step_year_before": t.get("step_year_before"),
                "topic_series_step_net_of_season": t.get("step_net_of_season"),
                "automated_share_before": share.get("before"),
                "automated_share_after": share.get("after"),
            })  # fmt: skip
    return out


def csv_bytes(found: list[dict[str, Any]]) -> bytes:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=[c for c, _ in COLUMNS], lineterminator="\n")
    w.writeheader()
    for r in found:
        w.writerow({k: "" if v is None else v for k, v in r.items()})
    return buf.getvalue().encode("utf-8")


def summary(found: list[dict[str, Any]], below: float = 0.95) -> dict[str, dict[str, Any]]:
    """Per date: the median net step of the totals, how many fall below ``below``, the lowest
    five, and the topic series' net steps of the Wikipedias named in the card."""
    out: dict[str, dict[str, Any]] = {}
    for day in DATES:
        part = [r for r in found if r["date"] == day]
        steps = sorted(r["totals_step_net_of_season"] for r in part)
        n = len(steps)
        median = (steps[n // 2] if n % 2 else (steps[n // 2 - 1] + steps[n // 2]) / 2) if n else 0
        lowest = sorted(part, key=lambda r: r["totals_step_net_of_season"])[:5]
        out[day] = {
            "wikipedias": n,
            "median": median,
            "below": sum(s < below for s in steps),
            "lowest": [(r["project"], r["totals_step_net_of_season"]) for r in lowest],
            "topics": {r["project"]: r["topic_series_step_net_of_season"] for r in part},
        }
    return out
