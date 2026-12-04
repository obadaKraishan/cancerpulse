"""A small pilot: about 20 topics in 10 Wikipedias, and the country files for a few days.

Raw answers are written once to ``data/raw/pilot/`` (the external drive); every summary is an
aggregate (counts, shares, medians, sizes), never a page-view table.

Steps, each its own command and each resumable (a raw file that exists is not fetched again):

1. ``views``: daily views of each topic's article from 2015-07-01, one per-article call each;
2. ``redirects``: the redirects to each article, per Wikipedia;
3. ``redirect_views``: views of the redirects of a few English articles (capped), to size the
   share of readers who arrive through a redirect;
4. ``moves``: for series that start late, the move log of their redirects (capped), to tell a
   moved page from a new one;
5. ``dp``: the differentially private country files for a few days, filtered to the topics.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import statistics
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from cancerpulse import dpviews, durable, pageviews, wikipedia
from cancerpulse.client import WikimediaClient

START = date(2015, 7, 1)
PROJECTS = (
    "en.wikipedia", "de.wikipedia", "es.wikipedia", "fr.wikipedia", "it.wikipedia",
    "ja.wikipedia", "pt.wikipedia", "ru.wikipedia", "zh.wikipedia", "ar.wikipedia",
)  # fmt: skip
#: English titles of the pilot topics: 11 cancers, 4 screening tests, 4 treatments, 1 drug.
TITLES = (
    "Breast cancer", "Lung cancer", "Prostate cancer", "Colorectal cancer", "Cervical cancer",
    "Pancreatic cancer", "Leukemia", "Melanoma", "Glioblastoma", "Hodgkin lymphoma",
    "Ovarian cancer", "Mammography", "Pap test", "Colonoscopy", "Prostate-specific antigen",
    "Chemotherapy", "Radiation therapy", "Cancer immunotherapy", "CAR T cell", "Pembrolizumab",
)  # fmt: skip
LATE_START_DAYS = 30


def plan(topics_csv: Path | str, titles_csv: Path | str) -> list[dict[str, Any]]:
    """One row per pilot topic and Wikipedia, with the title (None when there is no article)."""
    with Path(topics_csv).open(newline="", encoding="utf-8") as fh:
        by_title = {r["en_title"]: r for r in csv.DictReader(fh) if r["en_title"]}
    missing = [t for t in TITLES if t not in by_title]
    if missing:
        raise ValueError(f"pilot titles not in the topic set: {missing}")
    qids = {by_title[t]["qid"]: by_title[t] for t in TITLES}
    titles: dict[tuple[str, str], str] = {}
    with Path(titles_csv).open(newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r["qid"] in qids and r["project"] in PROJECTS:
                titles[(r["qid"], r["project"])] = r["title"]
    return [
        {"qid": q, "kind": row["kind"], "en_title": row["en_title"], "project": p,
         "title": titles.get((q, p))}
        for q, row in qids.items()
        for p in PROJECTS
    ]  # fmt: skip


def safe_name(title: str) -> str:
    """A file name for a title (the title's characters kept where they are safe)."""
    return re.sub(r"[^\w.-]+", "_", title, flags=re.UNICODE)[:150]


def saved_title(path: Path) -> str | None:
    return json.loads(path.read_text(encoding="utf-8")).get("title") if path.exists() else None


def redirect_views_path(folder: Path, title: str) -> Path:
    """The file for one redirect's views.

    The plain name is the title made safe; when that name already holds another title (the
    drive's file system may ignore case: "Bronchogenic Carcinoma" and "Bronchogenic carcinoma"
    are one name there), a short hash of the exact title is added.
    """
    plain = folder / f"{safe_name(title)}.json"
    holder = saved_title(plain)
    if holder is None or holder == title:
        return plain
    digest = hashlib.sha1(title.encode("utf-8")).hexdigest()[:8]
    return folder / f"{safe_name(title)}_{digest}.json"


def write_raw(path: Path, record: dict[str, Any]) -> None:
    """Write one raw answer once, read-only, flushed to the drive."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    durable.publish(tmp, path, read_only=True)


def fetch_series(
    client: WikimediaClient, project: str, title: str, end: date, path: Path, when: str
) -> bool:
    """Fetch one article's daily views once into ``path``; False when it was already there."""
    if path.exists():
        return False
    url = pageviews.per_article_url(project, title, START, end)
    resp = client.get(url)
    body = resp.json() if resp.status_code == 200 else None
    if resp.status_code not in (200, 404):
        resp.raise_for_status()
    write_raw(
        path,
        {"project": project, "title": title, "start": START.isoformat(), "end": end.isoformat(),
         "status": resp.status_code, "retrieved": when, "body": body},
    )  # fmt: skip
    return True


def views_path(raw: Path, project: str, qid: str) -> Path:
    return raw / "pilot" / "pageviews" / project / f"{qid}.json"


def fetch_views(
    client: WikimediaClient, rows: list[dict[str, Any]], end: date, raw: Path, when: str
) -> int:
    n = 0
    for row in rows:
        if row["title"]:
            path = views_path(raw, row["project"], row["qid"])
            n += fetch_series(client, row["project"], row["title"], end, path, when)
    return n


def fetch_redirects(
    client: WikimediaClient, rows: list[dict[str, Any]], raw: Path, when: str
) -> int:
    n = 0
    for project in PROJECTS:
        path = raw / "pilot" / "redirects" / f"{project}.json"
        if path.exists():
            continue
        titles = [r["title"] for r in rows if r["project"] == project and r["title"]]
        found = wikipedia.redirects(client, project, titles)
        write_raw(path, {"project": project, "retrieved": when, "redirects": found})
        n += 1
    return n


def load_redirects(raw: Path) -> dict[str, dict[str, list[str]]]:
    out = {}
    for path in sorted((raw / "pilot" / "redirects").glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        out[data["project"]] = data["redirects"]
    return out


def fetch_redirect_views(
    client: WikimediaClient,
    rows: list[dict[str, Any]],
    raw: Path,
    end: date,
    when: str,
    sample: tuple[str, ...],
    cap: int,
) -> int:
    """Views of every redirect to a few English articles, at most ``cap`` calls in all."""
    redirects = load_redirects(raw).get("en.wikipedia", {})
    n = 0
    for row in rows:
        if row["project"] != "en.wikipedia" or row["en_title"] not in sample:
            continue
        for title in redirects.get(row["title"], []):
            path = redirect_views_path(raw / "pilot" / "redirect_views" / row["qid"], title)
            if path.exists():
                continue
            if n >= cap:
                return n
            n += fetch_series(client, "en.wikipedia", title, end, path, when)
    return n


def series(path: Path, end: date) -> dict[date, int] | None:
    """Daily views from a raw answer, with omitted days as zero (the per-article API omits
    days without views); None when the answer was 404 (no views, or not loaded)."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if data["status"] == 404 or not data["body"]:
        return None
    found: dict[date, int] = {}
    for item in data["body"].get("items", []):
        stamp = item["timestamp"]
        found[date(int(stamp[:4]), int(stamp[4:6]), int(stamp[6:8]))] = int(item["views"])
    day = date.fromisoformat(data["start"])
    while day <= end:
        found.setdefault(day, 0)
        day += timedelta(days=1)
    return found


def first_day_with_views(values: dict[date, int]) -> date | None:
    days = [d for d, v in sorted(values.items()) if v > 0]
    return days[0] if days else None


def late_starts(rows: list[dict[str, Any]], raw: Path, end: date) -> list[dict[str, Any]]:
    """Series whose first day with views comes more than 30 days after 2015-07-01.

    A series the API answered with 404 (no views in the whole span, or not loaded) is not
    counted here; the summary counts those apart.
    """
    out = []
    for row in rows:
        path = views_path(raw, row["project"], row["qid"])
        if not row["title"] or not path.exists():
            continue
        values = series(path, end)
        if values is None:
            continue  # a 404: no views at all (counted apart), not a late start
        first = first_day_with_views(values)
        if first is None or first > START + timedelta(days=LATE_START_DAYS):
            out.append({**row, "first_day": first.isoformat() if first else None})
    return out


def check_moves(
    client: WikimediaClient,
    late: list[dict[str, Any]],
    raw: Path,
    when: str,
    cap: int,
) -> int:
    """The move log of each late series' redirects (at most ``cap`` calls in all).

    A series too large for what is left of the cap is skipped, and the summary says how many
    late series were checked.
    """
    redirects = load_redirects(raw)

    def titles_of(row: dict[str, Any]) -> list[str]:
        return redirects.get(row["project"], {}).get(row["title"], [])

    n = 0
    # Fewest redirects first, so the cap covers as many series as it can.
    for row in sorted(late, key=lambda r: (len(titles_of(r)), r["project"], r["qid"])):
        path = raw / "pilot" / "moves" / row["project"] / f"{row['qid']}.json"
        if path.exists():
            continue
        titles = titles_of(row)
        if n + len(titles) > cap:
            continue
        found = {t: wikipedia.moves_from(client, row["project"], t) for t in titles}
        n += len(titles)
        write_raw(path, {"project": row["project"], "title": row["title"], "retrieved": when,
                         "moves": found})  # fmt: skip
    return n


def fetch_dp(client: WikimediaClient, days: list[date], raw: Path) -> list[Path | None]:
    return [dpviews.fetch_day(client, d, raw / "dp")[0] for d in days]


def dp_summary(rows: list[dict[str, Any]], raw: Path, days: list[date]) -> list[dict[str, Any]]:
    """Coverage of the pilot pages in the country files, per day (aggregates only).

    A row is missing when the page has no row for a country that is published that day:
    either fewer than 90 noisy views there (550 or 1,000 for medium and higher risk
    countries), or no views at all. Missing rows are not zeros and are never filled in.
    """
    pairs = {(r["qid"], r["project"]) for r in rows if r["title"]}
    qids = {q for q, _ in pairs}
    out = []
    for day in days:
        path = raw / "dp" / dpviews.CURRENT / f"{day.isoformat()}.tsv"
        if not path.exists() or path.stat().st_size == 0:
            out.append({"day": day.isoformat(), "file": False})
            continue
        countries: set[str] = set()
        per_pair: dict[tuple[str, str], set[str]] = defaultdict(set)
        other_projects: Counter[str] = Counter()
        tally = dpviews.count_rows(path)
        for r in dpviews.iter_rows(path):
            countries.add(r.country)
            if r.item_id in qids:
                if (r.item_id, r.project) in pairs:
                    per_pair[(r.item_id, r.project)].add(r.country)
                else:
                    other_projects[r.project] += 1
        cells = len(pairs) * len(countries)
        found = sum(len(c) for c in per_pair.values())
        counts = [len(per_pair.get(p, set())) for p in sorted(pairs)]
        by_project = Counter(p for (_, p), c in per_pair.items() if c)
        by_kind: Counter[str] = Counter()
        for r in rows:
            if r["title"] and per_pair.get((r["qid"], r["project"])):
                by_kind[r["kind"]] += 1
        out.append(
            {
                "day": day.isoformat(),
                "file": True,
                "file_bytes": path.stat().st_size,
                "rows_read": tally["read"],
                "rows_skipped": tally["skipped"],
                "countries_published": len(countries),
                "pilot_pairs": len(pairs),
                "pairs_with_any_country_row": sum(1 for c in counts if c),
                "pairs_with_any_country_row_by_project": dict(sorted(by_project.items())),
                "pairs_with_any_country_row_by_kind": dict(sorted(by_kind.items())),
                "median_countries_per_pair": statistics.median(counts) if counts else 0,
                "max_countries_per_pair": max(counts) if counts else 0,
                "pair_country_cells": cells,
                "rows_found": found,
                "share_of_cells_missing": round(1 - found / cells, 4) if cells else None,
                "rows_for_pilot_items_in_other_wikis": sum(other_projects.values()),
            }
        )
    return out


def summary(rows: list[dict[str, Any]], raw: Path, end: date, days: list[date]) -> dict[str, Any]:
    """Aggregates over the pilot: coverage, sizes, redirects, moves and the country files."""
    planned = len(rows)
    with_article = [r for r in rows if r["title"]]
    fetched, nbytes, not_found, totals, medians, firsts = 0, 0, 0, [], [], []
    by_project: dict[str, Counter[str]] = defaultdict(Counter)
    for r in rows:
        by_project[r["project"]]["planned"] += 1
        if not r["title"]:
            continue
        by_project[r["project"]]["with_article"] += 1
        path = views_path(raw, r["project"], r["qid"])
        if not path.exists():
            continue
        fetched += 1
        nbytes += path.stat().st_size
        values = series(path, end)
        if values is None:
            not_found += 1
            continue
        by_project[r["project"]]["with_views"] += 1
        totals.append(sum(values.values()))
        medians.append(statistics.median(values.values()))
        first = first_day_with_views(values)
        if first:
            firsts.append(first)
    days_span = (end - START).days + 1
    late = late_starts(rows, raw, end)
    redirects = load_redirects(raw)
    per_page = [len(v) for p in redirects.values() for v in p.values()]
    share = []
    for r in with_article:
        folder = raw / "pilot" / "redirect_views" / r["qid"]
        if r["project"] != "en.wikipedia" or not folder.exists():
            continue
        main = series(views_path(raw, r["project"], r["qid"]), end) or {}
        via = sum(sum((series(p, end) or {}).values()) for p in folder.glob("*.json"))
        total = sum(main.values()) + via
        if total:
            share.append(
                {"redirects_fetched": len(list(folder.glob("*.json"))),
                 "share_via_redirects": round(via / total, 4)}
            )  # fmt: skip
    moves = []
    for path in sorted((raw / "pilot" / "moves").glob("*/*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        since = START.isoformat()
        into = [
            m for ms in data["moves"].values() for m in ms
            if m.get("to_title") == data["title"] and (m.get("timestamp") or "") >= since
        ]  # fmt: skip
        moves.append(bool(into))
    return {
        "span": {"start": START.isoformat(), "end": end.isoformat(), "days": days_span},
        "topics": len({r["qid"] for r in rows}),
        "wikipedias": len(PROJECTS),
        "pairs_planned": planned,
        "pairs_with_article": len(with_article),
        "pairs_fetched": fetched,
        "pairs_404": not_found,
        "by_project": {p: dict(c) for p, c in sorted(by_project.items())},
        "raw_bytes": nbytes,
        "raw_bytes_per_series": round(nbytes / fetched) if fetched else 0,
        "series_days": days_span,
        "total_views_all_series": sum(totals),
        "median_of_series_medians_daily": statistics.median(medians) if medians else None,
        "series_starting_late": len(late),
        "late_starts_first_day_by_year": dict(
            sorted(Counter((x["first_day"] or "none")[:4] for x in late).items())
        ),
        "redirects": {
            "pages": len(per_page),
            "total": sum(per_page),
            "median_per_page": statistics.median(per_page) if per_page else None,
            "max_per_page": max(per_page) if per_page else None,
        },
        "redirect_view_sample": share,
        "late_series_checked_for_moves": len(moves),
        "late_series_with_a_move_into_the_title": sum(moves),
        "dp": dp_summary(rows, raw, days),
    }
