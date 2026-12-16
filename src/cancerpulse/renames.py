"""Rename checks for series whose views start late, within a cap on Action API calls.

A series whose first day with views comes more than 30 days after 2015-07-01 is either a new
article or one renamed inside the span (its views before the move are under its old title).
For each such series, core Wikipedias first and most-read first, until the cap:

1. its redirects (one call per Wikipedia covers 50 series): a renamed article keeps a redirect
   at its old title, so a series with no redirect was not renamed;
2. its first revision's date (one call): an article created when its views start is new;
3. otherwise the move log of each redirect (one call each): a move from the redirect into the
   title, dated inside the span, makes the redirect an old title to join.

No call asks for user names. Each series' findings are written once, by id, to
``data/raw/renames/<day>/<project>/<qid>.json.gz``; ``renames.json`` (in the build folder)
lists the series checked and the old titles to join, whose views are then fetched once each.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from cancerpulse import backfill, pageviews, wikipedia
from cancerpulse.client import CallCapReached, SourceBlocked, WikimediaClient
from cancerpulse.wikidata import api_for_project

NEW_PAGE_DAYS = 2  # created at most this many days before its first views: a new article

Say = Callable[[str], None]


def first_revision(client: WikimediaClient, project: str, title: str) -> date | None:
    """The day of the article's first revision (its creation, under whatever title)."""
    data = client.action_api(
        api_for_project(project),
        {"action": "query", "prop": "revisions", "titles": title, "rvlimit": "1",
         "rvdir": "newer", "rvprop": "timestamp"},
    )  # fmt: skip
    for page in data.get("query", {}).get("pages", []):
        revs = page.get("revisions") or []
        if revs:
            return datetime.fromisoformat(revs[0]["timestamp"].replace("Z", "+00:00")).date()
    return None


def order(late: list[dict[str, Any]], core: set[str]) -> list[dict[str, Any]]:
    """Core Wikipedias first, then the most-read series first."""
    return sorted(late, key=lambda r: (r["project"] not in core, -r["views"], r["project"],
                                       r["qid"]))  # fmt: skip


def earlier_results(raw: Path) -> dict[tuple[str, str], Path]:
    """Series already checked on any day: ``(qid, project)`` to the newest finding's file."""
    found: dict[tuple[str, str], Path] = {}
    base = raw / "renames"
    for day_dir in sorted(base.iterdir()) if base.exists() else []:
        for path in day_dir.glob("*/*.json.gz"):
            found[(path.name.removesuffix(".json.gz"), path.parent.name)] = path
    return found


def check(
    client: WikimediaClient,
    raw: Path,
    late: list[dict[str, Any]],
    core: set[str],
    cap: int,
    day: date,
    start: date = backfill.START,
    say: Say = print,
) -> dict[str, Any]:
    """Check late series until ``cap`` Action API calls; returns what was found. A series
    checked on an earlier day is read from its file, not asked again."""
    base = client.budget.calls
    results: list[dict[str, Any]] = []
    earlier = earlier_results(raw)

    def used() -> int:
        return client.budget.calls - base

    outcome: Counter[str] = Counter()
    redirects_of: dict[str, dict[str, list[str]]] = {}
    stopped = ""
    for s in order(late, core):
        path = raw / "renames" / day.isoformat() / s["project"] / f"{s['qid']}.json.gz"
        before = earlier.get((s["qid"], s["project"]))
        if before is not None:
            found = backfill.read_gz(before)
            results.append(found)
            outcome[found["outcome"]] += 1
            continue
        try:
            if s["project"] not in redirects_of:
                if used() + 1 > cap:
                    stopped = "cap"
                    break
                titles = [
                    x["title"] for x in late
                    if x["project"] == s["project"] and (x["qid"], x["project"]) not in earlier
                ]  # fmt: skip
                redirects_of[s["project"]] = wikipedia.redirects(client, s["project"], titles)
            reds = redirects_of[s["project"]].get(s["title"], [])
            found: dict[str, Any] = {"qid": s["qid"], "project": s["project"],
                                     "title": s["title"], "first_day": s["first_day"],
                                     "redirects": len(reds), "old_titles": []}  # fmt: skip
            if not reds:
                found["outcome"] = "no_redirect"
            else:
                if used() + 1 + len(reds) > cap:
                    stopped = "cap"
                    break
                created = first_revision(client, s["project"], s["title"])
                found["created"] = created.isoformat() if created else None
                first = date.fromisoformat(s["first_day"]) if s["first_day"] else None
                if created and first and created >= first - timedelta(days=NEW_PAGE_DAYS):
                    found["outcome"] = "new_page"
                else:
                    for r in reds:
                        for m in wikipedia.moves_from(client, s["project"], r):
                            when = (m.get("timestamp") or "")[:10]
                            if m.get("to_title") == s["title"] and when >= start.isoformat():
                                found["old_titles"].append({"title": r, "moved": when})
                    found["outcome"] = "renamed" if found["old_titles"] else "no_move_found"
        except (SourceBlocked, CallCapReached) as exc:
            stopped = f"{type(exc).__name__}: {exc}"
            break
        backfill.write_gz(path, found)
        results.append(found)
        outcome[found["outcome"]] += 1
    say(
        f"renames: {len(results)} of {len(late)} late series checked, {used()} calls; "
        f"{dict(outcome)} {stopped}"
    )
    return {"late_series": len(late), "checked": len(results), "calls": used(),
            "outcome": dict(outcome), "stopped": stopped, "results": results}  # fmt: skip


def fetch_old_title(
    client: WikimediaClient,
    raw: Path,
    project: str,
    qid: str,
    title: str,
    start: date,
    end: date,
) -> str:
    """Fetch one old title's views for a span, once (the file is named by the item's id and a
    hash of the title). Returns ``exists`` when it is stored already, else the HTTP status.
    The backfill and the weekly update both store old titles through this."""
    path = backfill.old_title_path(raw, start, end, project, qid, title)
    if path.exists():
        return "exists"
    resp = client.get(pageviews.per_article_url(project, title, start, end))
    if resp.status_code not in (200, 404):
        resp.raise_for_status()
    backfill.write_gz(path, {
        "project": project, "qid": qid, "title": title,
        "start": start.isoformat(), "end": end.isoformat(), "agent": "user",
        "access": "all-access", "status": resp.status_code,
        "retrieved": client.last_when,
        "body": resp.json() if resp.status_code == 200 else None,
    }, raw)  # fmt: skip
    return str(resp.status_code)


def fetch_old_views(
    client: WikimediaClient,
    raw: Path,
    results: list[dict[str, Any]],
    start: date,
    end: date,
    say: Say = print,
) -> list[dict[str, Any]]:
    """Fetch each old title's views once (named by id and a hash of the title)."""
    joins = []
    for r in results:
        for old in r.get("old_titles", []):
            fetch_old_title(client, raw, r["project"], r["qid"], old["title"], start, end)
            path = backfill.old_title_path(raw, start, end, r["project"], r["qid"], old["title"])
            joins.append({"qid": r["qid"], "project": r["project"], "old_title": old["title"],
                          "moved": old["moved"], "path": str(path.relative_to(raw))})  # fmt: skip
    say(f"old titles: {len(joins)} joined")
    return joins


def write_renames(build: Path, checked: dict[str, Any], joins: list[dict[str, Any]]) -> None:
    out = build / "renames"
    out.mkdir(parents=True, exist_ok=True)
    (out / "renames.json").write_text(json.dumps({
        "checked": [[r["qid"], r["project"], r["outcome"]] for r in checked["results"]],
        "joins": joins,
    }, indent=1) + "\n", encoding="utf-8")  # fmt: skip
    summary = {k: v for k, v in checked.items() if k != "results"}
    summary["renamed"] = sum(1 for r in checked["results"] if r["outcome"] == "renamed")
    summary["old_titles_joined"] = len(joins)
    (out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
