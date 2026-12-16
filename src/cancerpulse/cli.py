"""The ``cancerpulse`` command line.

Every command that sends requests builds one :class:`~cancerpulse.client.WikimediaClient` whose
budget starts from the calls already in the usage log since ``--since`` (by default
``$CANCERPULSE_SINCE``, else midnight UTC today), so caps hold across commands.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable, Sequence
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from cancerpulse import (
    __version__,
    backfill,
    breaks,
    calendar_build,
    country,
    cover,
    events,
    pilot,
    release,
    renames,
    review,
    shift,
    tables,
    topics,
    update,
    validate,
    wikidata,
)
from cancerpulse.client import (
    DEFAULT_CAPS,
    DEFAULT_GROUP_CAPS,
    DEFAULT_MAX_BYTES,
    Budget,
    CallCapReached,
    SourceBlocked,
    UsageLog,
    WikimediaClient,
    now_utc,
)
from cancerpulse.durable import StoreGone
from cancerpulse.lock import Pacer, WikimediaLock, in_quiet_window

MIN_INTERVAL = 1.05  # seconds between request starts: at most about 57 requests a minute
ENV_SINCE = "CANCERPULSE_SINCE"
#: A session's caps, as the maintainer approved them (gitignored; the defaults apply without it).
CAPS_FILE = Path("data") / "interim" / "session_caps.json"
#: Days where a source lists no row, checked by ``validate`` and named in the card.
KNOWN_GAPS = Path("data") / "known_gaps.csv"

Say = Callable[[str], None]


def default_since() -> str:
    env = os.environ.get(ENV_SINCE)
    if env:
        return env
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00Z")


def usage_log(root: Path) -> UsageLog:
    return UsageLog(root / "data" / "usage_log.csv")


def session_caps(root: Path) -> dict[str, Any]:
    """The caps for this session: ``data/interim/session_caps.json`` when it exists, e.g.
    ``{"caps": {"analytics": 8000, "wdqs": 8}, "groups": {"action": [["action", "wikidata"],
    1500]}, "max_bytes": 6000000000}``; otherwise the client's defaults."""
    path = root / CAPS_FILE
    if not path.exists():
        return {"caps": DEFAULT_CAPS, "groups": DEFAULT_GROUP_CAPS, "max_bytes": DEFAULT_MAX_BYTES}
    data = json.loads(path.read_text(encoding="utf-8"))
    groups = {k: (tuple(v[0]), int(v[1])) for k, v in data.get("groups", {}).items()}
    return {
        "caps": {k: int(v) for k, v in data.get("caps", {}).items()},
        "groups": groups,
        "max_bytes": int(data.get("max_bytes", DEFAULT_MAX_BYTES)),
    }


def make_client(args: argparse.Namespace, session: Any = None) -> WikimediaClient:
    root = Path(args.root)
    log = usage_log(root)
    caps = session_caps(root)
    # A command's own caps (the weekly job's) replace the session's.
    if getattr(args, "cap_analytics", None) is not None:
        caps["caps"] = {**caps["caps"], "analytics": args.cap_analytics}
    if getattr(args, "cap_action", None) is not None:
        caps["groups"] = {**caps["groups"], "action": (("action", "wikidata"), args.cap_action)}
    if getattr(args, "max_bytes", None) is not None:
        caps["max_bytes"] = args.max_bytes
    budget = Budget.from_log(
        log.rows(),
        args.since,
        caps=caps["caps"],
        max_bytes=caps["max_bytes"],
        group_caps=caps["groups"],
    )
    lock = WikimediaLock(args.lock_file) if args.lock_file else WikimediaLock()
    return WikimediaClient(
        log,
        budget=budget,
        session=session,
        min_interval=args.min_interval,
        lock=lock,
        pacers={"analytics": Pacer()},
    )


def cmd_get(args: argparse.Namespace, say: Say, session: Any = None) -> int:
    """Save one URL's answer under ``data/interim/pages/`` (logged like every call)."""
    client = make_client(args, session)
    resp = client.get(args.url, accept=args.accept)
    out = Path(args.root) / "data" / "interim" / "pages" / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(resp.content or b"")
    say(f"{resp.status_code} {len(resp.content or b''):,} bytes -> {out}")
    say(f"session: {client.budget.calls:,} calls, {client.budget.bytes_used:,} bytes")
    return 0 if resp.status_code < 400 else 1


def cmd_get_list(args: argparse.Namespace, say: Say, session: Any = None) -> int:
    """Save several URLs, one at a time, from a file of ``name<TAB>url`` lines.

    Names that are already saved are skipped, so a list can be run again after a stop.
    Lines starting with ``#`` are comments.
    """
    client = make_client(args, session)
    folder = Path(args.root) / "data" / "interim" / "pages"
    folder.mkdir(parents=True, exist_ok=True)
    failed = 0
    for line in Path(args.list).read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        name, url = line.split("\t", 1)
        out = folder / name.strip()
        if out.exists():
            continue
        try:
            resp = client.get(url.strip(), accept=args.accept)
        except SourceBlocked as exc:
            say(f"{name}: stopped ({exc})")
            failed += 1
            continue
        out.write_bytes(resp.content or b"")
        failed += resp.status_code >= 400
        say(f"{name}: {resp.status_code} {len(resp.content or b''):,} bytes")
    say(f"session: {client.budget.calls:,} calls, {client.budget.bytes_used:,} bytes")
    return 1 if failed else 0


def cmd_wdqs_probe(args: argparse.Namespace, say: Say, session: Any = None) -> int:
    """Send one small query to the Wikidata Query Service and report how it answered."""
    client = make_client(args, session)
    rows = wikidata.sparql(client, topics.PROBE_QUERY)
    say(f"the query service answered: {len(rows)} rows ({', '.join(r['item'] for r in rows)})")
    return 0


def cmd_topics(args: argparse.Namespace, say: Say, session: Any = None) -> int:
    """Build the topic set (three queries and the English Wikipedia's API)."""
    client = make_client(args, session)
    summary = topics.build(client, args.seed, args.root, say=say)
    for key, value in summary.items():
        say(f"{key}: {value}")
    say(f"session: {client.budget.calls:,} calls, {client.budget.bytes_used:,} bytes")
    return 0


def cmd_review(args: argparse.Namespace, say: Say, session: Any = None) -> int:
    """``sheet``: write the review workbook; ``apply``: freeze the topic set from its answers."""
    root = Path(args.root)
    topics_, titles, exclusions = review.load_build(root)
    items = review.load_cancer_items(root)
    client = make_client(args, session)
    prevention, prevention_titles, unresolved = review.prevention_candidates(client, root)
    if unresolved:
        say(f"prevention titles with no article: {', '.join(unresolved)}")
    if args.step == "sheet":
        rows = review.sheet_rows(topics_, exclusions, prevention, items)
        review.write_sheet(args.sheet, rows)
        by_section: dict[str, int] = {}
        for r in rows:
            by_section[r["section"]] = by_section.get(r["section"], 0) + 1
        say(f"{len(rows)} rows ({by_section}) -> {args.sheet}")
        return 0
    answers = review.read_answers(args.sheet)
    edited: dict[str, Any] = {}
    for a in answers:
        if a["answer"] != "edit":
            continue
        edit = review.parse_edit(a["edit_to"])
        if edit.title:
            cache = root / "data" / "interim" / "topics"
            found = topics.cached_resolve(
                client, [edit.title], cache / f"resolved_edit_{a['qid']}.json"
            )[edit.title]
            if not found.qid:
                raise review.ReviewError(f"{a['qid']}: no article titled {edit.title!r}")
            rows = topics.cached_sparql(
                client, topics.SEED_ARTICLES_QUERY % f"wd:{found.qid}",
                cache / f"wdqs_edit_{a['qid']}.json",
            )  # fmt: skip
            item = topics.collect_articles(rows).get(found.qid, {"label": None, "titles": {}})
            new = review.Topic(
                qid=found.qid, kind=a["kind"] or "treatment", label_en=item["label"],
                en_title=found.title, wikipedias=len(item["titles"]), selected_by="seed_list",
                provenance="llm_drafted_human_edited", model=topics.SEED_MODEL,
            )  # fmt: skip
            edited[a["qid"]] = (new, item["titles"])
    frozen = review.freeze(
        answers, topics_, titles, exclusions, prevention, prevention_titles, items, edited
    )
    core = review.core_projects(root / "data" / "topics" / "languages.csv")
    out = root / "data" / "topics" / f"v{args.version}"
    review.write_frozen(out, frozen, core)
    for key, value in frozen.counts.items():
        say(f"{key}: {value}")
    say(f"topic set v{args.version} -> {out}")
    return 0


def raw_dir(root: Path) -> Path:
    """``data/raw``, which must lead to a folder (the external drive must be mounted)."""
    raw = root / "data" / "raw"
    if not raw.resolve().is_dir():
        raise SystemExit(f"{raw} does not lead to a folder: is the external drive mounted?")
    return raw


def build_dir(root: Path) -> Path:
    """``data/build``: derived files (tables, packs, progress), on the external drive."""
    build = root / "data" / "build"
    if not build.resolve().is_dir():
        raise SystemExit(f"{build} does not lead to a folder: is the external drive mounted?")
    return build


def read_series_list(path: Path | str, code_selected: Path | str | None) -> list[backfill.Series]:
    """Series from a ``qid,project,title`` file; with ``code_selected`` (a topics file), only the
    items the ICD-code rule chose, without the doubtful ones."""
    rows = review.read_series(path)
    if code_selected:
        keep = {
            t.qid
            for t in topics.read_topics(code_selected)
            if t.selected_by != "seed_list" and t.qid not in review.DOUBTFUL
        }
        rows = [r for r in rows if r["qid"] in keep]
    return [backfill.Series(r["qid"], r["project"], r["title"]) for r in rows]


def cmd_backfill(args: argparse.Namespace, say: Say, session: Any = None) -> int:
    """``totals``, ``views`` (resumable) or ``check`` (no requests)."""
    root = Path(args.root)
    raw = raw_dir(root)
    build = build_dir(root)
    start, end = backfill.START, date.fromisoformat(args.end)
    series = read_series_list(args.series, args.code_selected_only)
    projects = sorted({s.project for s in series})
    if args.projects_from:
        projects = sorted(set(projects) | set(review.core_projects(args.projects_from, 1)))
    out_dir = build / "backfill"
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.step == "check":
        views = backfill.check_views(raw, series, start, end)
        totals = backfill.check_totals(raw, projects, start, end, args.agent)
        result = {"views": {k: v for k, v in views.items() if k != "late"}, "totals": totals}
        (out_dir / "check.json").write_text(json.dumps(result, indent=1) + "\n", "utf-8")
        (out_dir / "late.json").write_text(json.dumps(views["late"]) + "\n", "utf-8")
        say(json.dumps(result["views"]["outcomes"]))
        say(
            f"late starts {views['late_starts']:,}; with problems {views['with_problems']:,}; "
            f"totals {totals['outcomes']}; not ending on {end}: {totals['not_ending_on_end']}"
        )
        return 0
    if in_quiet_window():
        say("Mondays 10:30-13:00 Central are kept free for another project's weekly job.")
        return 5
    client = make_client(args, session)
    if args.step == "titles":
        result = backfill.check_titles(client, raw, series, datetime.now(timezone.utc).date(), say)
        (out_dir / "titles.json").write_text(json.dumps(result, indent=1) + "\n", "utf-8")
    elif args.step == "totals":
        backfill.run_totals(client, raw, projects, start, end, args.agent, say=say)
    else:
        pilot_root = raw / "pilot" if (raw / "pilot").is_dir() else None
        progress = backfill.run_views(
            client, raw, series, start, end, out_dir / "progress.json", pilot_root, say=say
        )
        say(
            f"views: {progress.done:,} of {progress.planned:,} done; "
            f"{progress.fetched:,} fetched, {progress.reused:,} reused this run; "
            f"{len(progress.failures):,} failures {progress.stopped}"
        )
    say(f"session: {client.budget.calls:,} calls, {client.budget.bytes_used:,} bytes")
    return 0


def cmd_shift(args: argparse.Namespace, say: Say, session: Any = None) -> int:
    """The step around a day in the totals (user and automated) and in the topic series."""
    root = Path(args.root)
    raw = raw_dir(root)
    start, end = backfill.START, date.fromisoformat(args.end)
    day = date.fromisoformat(args.day)
    core = review.core_projects(args.languages)

    def load(project: str, agent: str) -> dict[date, int] | None:
        path = backfill.totals_path(raw, start, end, project, agent)
        return backfill.series_values(backfill.read_gz(path)) if path.exists() else None

    user = {p: v for p in core if (v := load(p, "user")) is not None}
    automated = {p: v for p in core if (v := load(p, "automated")) is not None}
    result = shift.measure(user, automated, day)
    if args.series and Path(args.series).exists():
        sums: dict[str, dict[date, int]] = {}
        for s in read_series_list(args.series, None):
            if s.project not in core:
                continue
            path = backfill.views_path(raw, start, end, s.project, s.qid)
            if path.exists():
                values = backfill.series_values(backfill.read_gz(path))
                sums[s.project] = shift.summed([sums.get(s.project, {}), values])
        result["topic_series_sum"] = shift.measure(sums, {}, day)
        result["topic_series_sum"].pop("sum_of_wikipedias_with_both_agents")
        allsum = shift.summed(sums.values())
        result["topic_series_sum"]["all_core"] = {
            "step": shift._round(shift.step(allsum, day)),
            "step_year_before": shift._round(shift.step(allsum, shift.year_before(day))),
        }
    out = build_dir(root) / f"shift_{day.isoformat()}.json"
    out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    both = result["sum_of_wikipedias_with_both_agents"]
    say(
        f"{day}: user {both['user']}, automated {both['automated']}, "
        f"automated share {both['automated_share']}; median user step net of season "
        f"{result['user_step_net_of_season_median']} -> {out}"
    )
    return 0


def country_sources(root: Path) -> list[Path]:
    """Where daily country files are read: ``data/external/country_project_page`` (a read-only
    link to another project's copies), then this project's own ``data/raw/dp/``."""
    return [
        root / "data" / "external" / "country_project_page",
        root / "data" / "raw" / "dp" / "country_project_page",
    ]


def set_qids(root: Path) -> set[str]:
    """Every Wikidata id the topic set could hold (the first build, prevention, exclusions)."""
    qids = {r["qid"] for r in review.read_series(root / "data/interim/topics/titles.csv")}
    prev = root / "data" / "interim" / "topics" / "wdqs_prevention.json"
    if prev.exists():
        qids |= {r["item"] for r in json.loads(prev.read_text(encoding="utf-8"))}
    qids |= set(topics.read_exclusions(root / "data" / "topics" / "exclude.csv"))
    v1 = root / "data" / "topics" / "v1" / "series.csv"
    if v1.exists():
        qids |= {r["qid"] for r in review.read_series(v1)}
    return qids


def cmd_country(args: argparse.Namespace, say: Say, session: Any = None) -> int:
    """``extract`` the topic set's rows from the daily country files (no requests), or report
    their ``coverage`` for a series list."""
    root = Path(args.root)
    out_dir = build_dir(root) / "country" / "days"
    sources = country_sources(root)
    if args.step == "extract":
        days = sorted(
            date.fromisoformat(p.stem) for s in sources if s.is_dir() for p in s.glob("*.tsv")
        )
        last = date.fromisoformat(args.last) if args.last else days[-1]
        tally = country.extract(sources, set_qids(root), country.FIRST_DAY, last, out_dir, say)
        say(f"country extract to {last}: {tally}")
        return 0
    series = review.read_series(args.series)
    pairs = {(r["qid"], r["project"]) for r in series}
    kinds = {t.qid: t.kind for t in topics.read_topics(args.topics)}
    table = country.load(out_dir, pairs)
    result = country.coverage(table, pairs, kinds, country.day_stats(out_dir))
    out = build_dir(root) / "country" / f"coverage_{Path(args.series).parent.name}.json"
    out.write_text(json.dumps(result, indent=1, default=str) + "\n", encoding="utf-8")
    say(json.dumps({k: v for k, v in result.items() if not k.startswith("rows_by")}, default=str))
    return 0


def cmd_pilot(args: argparse.Namespace, say: Say, session: Any = None) -> int:
    """Run one step of the pilot; every step can be run again and fetches only what is new."""
    root = Path(args.root)
    raw = raw_dir(root)
    rows = pilot.plan(args.topics, args.titles)
    end = date.fromisoformat(args.end)
    days = [date.fromisoformat(d) for d in args.days.split(",")]
    when = now_utc()
    if args.step == "summary":
        out = root / "data" / "interim" / "pilot" / "summary.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        data = pilot.summary(rows, raw, end, days)
        out.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        say(f"summary -> {out}")
        return 0
    client = make_client(args, session)
    if args.step == "views":
        n = pilot.fetch_views(client, rows, end, raw, when)
    elif args.step == "redirects":
        n = pilot.fetch_redirects(client, rows, raw, when)
    elif args.step == "redirect-views":
        sample = tuple(s.strip() for s in args.sample.split(","))
        n = pilot.fetch_redirect_views(client, rows, raw, end, when, sample, args.cap)
    elif args.step == "moves":
        n = pilot.check_moves(client, pilot.late_starts(rows, raw, end), raw, when, args.cap)
    else:
        n = len([p for p in pilot.fetch_dp(client, days, raw) if p])
    say(f"{args.step}: {n} fetched")
    say(f"session: {client.budget.calls:,} calls, {client.budget.bytes_used:,} bytes")
    return 0


def cmd_calendar_sample(args: argparse.Namespace, say: Say, session: Any = None) -> int:
    """Write the calendar sample from the primary pages saved under data/interim/pages/."""
    root = Path(args.root)
    found = events.sample_events(
        root / "data" / "interim" / "pages", date.fromisoformat(args.retrieved)
    )
    out = root / "data" / "calendar" / "sample.csv"
    events.write_events(out, found)
    say(f"{len(found)} events -> {out}")
    return 0


def cmd_calendar(args: argparse.Namespace, say: Say, session: Any = None) -> int:
    """The calendar for the whole span, from the saved primary pages (no requests)."""
    root = Path(args.root)
    v1 = root / "data" / "topics" / "v1" / "topics.csv"
    set_ = topics.read_topics(v1 if v1.exists() else root / "data" / "topics" / "topics.csv")
    found, notes = calendar_build.build(
        root / "data" / "interim" / "pages",
        date.fromisoformat(args.retrieved),
        set_,
        date.fromisoformat(args.end),
    )
    events.write_events(root / "data" / "calendar" / "events.csv", found)
    out = build_dir(root) / "calendar_notes.json"
    out.write_text(json.dumps(notes, indent=1) + "\n", encoding="utf-8")
    say(
        f"{len(found)} events -> data/calendar/events.csv; {notes['by_kind']}; "
        f"without a topic: {notes['without_topic']}"
    )
    return 0


def cmd_tables(args: argparse.Namespace, say: Say, session: Any = None) -> int:
    """Build the release tables from the frozen topic set and the raw answers (no requests)."""
    root = Path(args.root)
    counts = tables.build_all(
        root / args.topic_dir, raw_dir(root), build_dir(root),
        root / "data" / "calendar" / "events.csv", date.fromisoformat(args.end), say=say,
    )  # fmt: skip
    say(json.dumps(counts))
    return 0


def cmd_validate(args: argparse.Namespace, say: Say, session: Any = None) -> int:
    """Check the built tables; exit 1 when a problem is found."""
    root = Path(args.root)
    result = validate.check(build_dir(root) / "tables", date.fromisoformat(args.end),
                            known_gaps=root / KNOWN_GAPS)  # fmt: skip
    (build_dir(root) / "tables" / "validate.json").write_text(
        json.dumps(result, indent=1) + "\n", encoding="utf-8"
    )
    say(json.dumps(result["rows"]))
    for p in result["problems"]:
        say(f"problem: {p}")
    say("validate: " + ("all checks passed" if not result["problems"] else "PROBLEMS"))
    return 1 if result["problems"] else 0


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def pack_facts(root: Path, topic_dir: Path, end: date, draft: bool = True) -> dict[str, Any]:
    """What the card says about this build, from the run's own summaries (counts only)."""
    build = build_dir(root)
    counts = _json(topic_dir / "review_counts.json") or {}
    answers = counts.get("answers", {})
    cov = _json(build / "country" / f"coverage_{topic_dir.name}.json") or {}
    cal = _json(build / "calendar_notes.json") or {}
    titles = _json(build / "backfill" / "titles.json") or {}
    states = {(x["qid"], x["project"]): x["state"] for x in titles.get("not_articles", [])}
    series = review.read_series(topic_dir / "series.csv")
    kept, left = tables.released(series, build)
    kept_qids = {s["qid"] for s in kept}
    labels = {t.qid: t.en_title or t.label_en or "" for t in topics.read_topics(
        topic_dir / "topics.csv")}  # fmt: skip
    without = []
    for qid in sorted({s["qid"] for s in series} - kept_qids, key=lambda q: int(q[1:])):
        why = sorted({states.get((s["qid"], s["project"]), "not a language edition")
                      for s in series if s["qid"] == qid})  # fmt: skip
        words = {"redirect": "its article is a redirect", "missing": "its article is missing"}
        reason = " or ".join(words.get(w, w) for w in why)
        without.append((qid, f"{labels.get(qid, '')}: {reason}"))
    seed_keep, seed_drop = answers.get("seed:keep", 0), answers.get("seed:drop", 0)
    by_kind_year = cal.get("by_kind_year", {})
    months = {y: by_kind_year.get(f"awareness_month:{y}", 0) for y in (2025, 2026)}
    fda = cal.get("fda", {}).get("by_page", {})
    sums = {}
    for day in breaks.DATES:
        sh = _json(build / f"shift_{day}.json") or {}
        both = sh.get("sum_of_wikipedias_with_both_agents", {}).get("user", {})
        if "step_net_of_season" in both:
            sums[day] = both["step_net_of_season"]
    gaps = sorted((p, d.isoformat()) for t, p, d in validate.read_known_gaps(root / KNOWN_GAPS)
                  if t == "totals_daily")  # fmt: skip
    citation = (
        "Kraishan, O. (2026). *CancerPulse: daily public attention to cancers, screening tests "
        "and treatments on Wikipedia* (Version {version}) [Data set]. Hugging Face. "
        f"{release.HF_URL}. See also `CITATION.cff`."
    )
    return {
        "draft": draft,
        "frozen": counts.get("topics_all"),
        "review": (
            f"of the {seed_keep + seed_drop} seed rows, {seed_keep} kept and {seed_drop} "
            f"dropped; {answers.get('prevention:keep', 0)} vaccines added; the "
            f"{answers.get('exclusion:keep', 0)} exclusions confirmed; "
            f"{answers.get('doubtful:drop', 0)} doubtful items excluded"
        ),
        "topics_without_series": without,
        "left_out": {
            **left,
            "redirect": sum(1 for v in states.values() if v == "redirect"),
            "missing": sum(1 for v in states.values() if v == "missing"),
        },
        "country": (
            f"Over {cov.get('days_with_file', 0):,} days, "
            f"{cov.get('series_with_any_row_ever', 0):,} of the topic set's "
            f"{cov.get('series_in_set', 0):,} series ({len(kept):,} released) ever had a "
            "country row; on a median day "
            f"{cov.get('series_with_a_row_per_day', {}).get('median', 0):,} did."
        )
        if cov
        else "",
        "calendar": {
            "read": "2026-12-04",
            "text": (
                f"{cal.get('by_kind', {}).get('awareness_month', 0)} US awareness months, "
                f"{cal.get('by_kind', {}).get('guideline', 0)} USPSTF final recommendations on "
                f"cancer and {cal.get('by_kind', {}).get('approval', 0)} FDA oncology approval "
                "notices, each with its source; dates, names and links only. **Awareness months "
                f"come only from presidential proclamations**: there is {_count(months[2026])} "
                f"in 2026 and {_count(months[2025])} in 2025. A month is still observed "
                "without a proclamation, so its absence here is not the absence of the "
                "observance. FDA's notices from 2023-01-19 come from FDA's page; earlier ones "
                "from copies of FDA's own pages, a Wayback Machine capture of 2023-01-21 "
                f"({fda.get('fda_wayback_onc_20230121.html', 0)} events), FDA's Archive-It "
                f"capture of 2020-12-19 ({fda.get('fda_archive_2017_2022.html', 0)}) and the "
                f"2017 Wayback capture FDA links ({fda.get('fda_archive_2006_2016.html', 0)}); "
                "`read_from` names each capture with its time. FDA's former page listed "
                f"hematology approvals too: {cal.get('without_topic', 0)} events link to no "
                "topic and are kept as listed. The calendar is refreshed in maintenance "
                "sessions, not by the weekly update; recurring observances from a US federal "
                "list wait for a later version."
            ),
        },
        "break_sums": sums,
        "gaps": gaps,
        "citation": citation,
    }


def _count(n: int) -> str:
    return {0: "none", 1: "one", 2: "two", 3: "three"}.get(n, f"{n:,}")


def cmd_release(args: argparse.Namespace, say: Say, session: Any = None) -> int:
    """``build`` a pack locally from the tables, ``check`` one, or prepare its ``kaggle``
    folder. Nothing is uploaded."""
    root = Path(args.root)
    build = build_dir(root)
    pack = Path(args.pack) if args.pack else build / "release" / args.version
    assets = root / args.assets
    if args.step == "build":
        topic_dir = root / args.topic_dir
        end = date.fromisoformat(args.end)
        previous = Path(args.previous) if args.previous else None
        try:
            manifest = release.build(
                build / "tables", pack, args.version, end, f"v{topic_dir.name.lstrip('v')}",
                pack_facts(root, topic_dir, end, draft=not args.final), root / "CITATION.cff",
                assets, breaks.rows(build), say=say, previous=previous,
            )  # fmt: skip
        except release.DraftAfterFinal as exc:
            say(f"problem: {exc}")
            say("release build: refused")
            return 1
        say(
            f"pack {args.version}: {len(manifest['files'])} files, "
            f"{sum(f['bytes'] for f in manifest['files']) / 1e6:,.1f} MB -> {pack}"
        )
    if args.step == "card":
        topic_dir = root / args.topic_dir
        manifest = json.loads((pack / "manifest.json").read_text(encoding="utf-8"))
        end = date.fromisoformat(manifest["span"]["end"])
        release.write_card(pack, build / "tables",
                           pack_facts(root, topic_dir, end, draft=not args.final),
                           breaks.rows(build))  # fmt: skip
        say(f"card of {pack.name} written" + (" (final, no DRAFT)" if args.final else ""))
    if args.step == "kaggle":
        out = Path(str(pack) + "-kaggle")
        description = (root / args.kaggle_description).read_text(encoding="utf-8")
        gaps = sorted((p, d.isoformat()) for t, p, d in validate.read_known_gaps(root / KNOWN_GAPS)
                      if t == "totals_daily")  # fmt: skip
        names = release.kaggle(pack, out, args.kaggle_owner, description, gaps)
        problems = release.kaggle_check(out, pack)
        say(f"Kaggle folder: {len(names)} files -> {out}")
    else:
        problems = release.check(pack, raw_dir(root) if args.raw else None, assets, args.final)
    (build / f"release_check_{pack.name}{'_kaggle' if args.step == 'kaggle' else ''}.json"
     ).write_text(json.dumps({"pack": pack.name, "problems": problems}, indent=1) + "\n",
                  "utf-8")  # fmt: skip
    for p in problems:
        say(f"problem: {p}")
    say("release check: " + ("all rules pass" if not problems else f"{len(problems)} PROBLEMS"))
    return 1 if problems else 0


def cmd_cover(args: argparse.Namespace, say: Say, session: Any = None) -> int:
    """Draw the two covers from the built tables into ``assets/`` (needs matplotlib)."""
    root = Path(args.root)
    end = date.fromisoformat(args.end)
    lines = cover.ridges(build_dir(root) / "tables", backfill.START, end, args.ridges)
    font_dir = root / args.font_dir
    assets = root / args.assets
    caption = (
        f"Daily views of the {len(lines)} most-read cancer articles in English Wikipedia, "
        f"July 2015 to {end:%B %Y}, each scaled to its own peak; breast cancer in rose, "
        "Octobers shaded"
    )
    source = (
        "Source: Wikimedia Analytics API (page views, CC0) · CancerPulse, "
        "huggingface.co/datasets/obadakr/cancerpulse · not medical advice"
    )
    cover.draw(assets / release.KAGGLE_COVER, lines, backfill.START, False, font_dir)
    cover.draw(assets / release.COVER, lines, backfill.START, True, font_dir, caption, source)
    say(f"covers drawn from {len(lines)} articles: {', '.join(r.name for r in lines)}")
    return 0


def old_titles_of(root: Path, series: list[backfill.Series]) -> list[update.OldTitle]:
    """The old titles the tables join to the released series (the renames file's joins), each
    once: the update asks for their views as it does for the series'."""
    found = tables.read_renames(build_dir(root) / "renames" / "renames.json", raw_dir(root))
    kept = {(s.qid, s.project) for s in series}
    return sorted(
        {
            update.OldTitle(qid, project, r.old_title)
            for (qid, project), joins in found.joins.items()
            if (qid, project) in kept
            for r in joins
        },
        key=lambda o: (o.project, o.qid, o.title),
    )


def cmd_update(args: argparse.Namespace, say: Say, session: Any = None) -> int:
    """Fetch the days after the last one stored (``--dry-run``: say what it would fetch, and
    whether its calls are within ``--cap-analytics``). Exit 75 when the last day did not come
    back for every call (the day check): the API had not published it, so no table should be
    built and a later run asks for it again. Exit 4 when a cap stopped the calls, a call
    failed or the store went away during the run, and 3 when the source refused: what is stored
    counts, and the next run asks the rest."""
    root = Path(args.root)
    raw = raw_dir(root)
    rows, _ = tables.released(review.read_series(args.series), build_dir(root))
    series = [backfill.Series(r["qid"], r["project"], r["title"]) for r in rows]
    core = sorted({r["project"] for r in rows if r.get("core") == "1"})
    old_titles = old_titles_of(root, series)
    through = date.fromisoformat(args.through)
    if args.dry_run:
        planned = update.plan(raw, series, through, core, old_titles)
        if args.cap_analytics is not None:
            planned["cap_analytics"] = args.cap_analytics
            planned["within_cap"] = planned["calls"] <= args.cap_analytics
        say(json.dumps(planned))
        say("dry run: no request sent")
        return 0
    if in_quiet_window():
        say("Mondays 10:30-13:00 Central are kept free for another project's weekly job.")
        return 5
    client = make_client(args, session)
    out = update.run(client, raw, build_dir(root), series, through, say=say, core=core,
                     old_titles=old_titles)  # fmt: skip
    say(json.dumps(out))
    say(f"session: {client.budget.calls:,} calls, {client.budget.bytes_used:,} bytes")
    check = out.get("day_check") or {}
    if check.get("verdict") in ("none", "some", "asked before"):
        say(update.not_published_message(check))
        return update.EXIT_DAY_NOT_PUBLISHED
    if out.get("stopped"):
        say(update.stopped_message(out["stopped"]))
        return 3 if out["stopped"].startswith("SourceBlocked") else 4
    failed = sum(
        (out.get(kind) or {}).get("failures", 0) for kind in ("new_series", "views", "old_titles")
    )
    if failed:
        say(update.failed_message(failed))
        return 4
    return 0


def cmd_renames(args: argparse.Namespace, say: Say, session: Any = None) -> int:
    """Rename checks for late series (at most ``--cap`` Action API calls) and the old titles'
    views; reads the late series from ``backfill check``."""
    root = Path(args.root)
    raw, build = raw_dir(root), build_dir(root)
    end = date.fromisoformat(args.end)
    kept, _ = tables.released(review.read_series(args.series), build)
    series = {(r["qid"], r["project"]): r for r in kept}
    core = {p for (_, p), s in series.items() if s.get("core") == "1"}
    late = []
    for x in json.loads((build / "backfill" / "late.json").read_text(encoding="utf-8")):
        s = series.get((x["qid"], x["project"]))
        if s is not None and (not args.core_only or s["project"] in core):
            late.append({**x, "title": s["title"]})
    if in_quiet_window():
        say("Mondays 10:30-13:00 Central are kept free for another project's weekly job.")
        return 5
    client = make_client(args, session)
    checked = renames.check(client, raw, late, core, args.cap, date.fromisoformat(args.day),
                            say=say)  # fmt: skip
    joins = renames.fetch_old_views(client, raw, checked["results"], backfill.START, end, say)
    renames.write_renames(build, checked, joins)
    say(f"session: {client.budget.calls:,} calls, {client.budget.bytes_used:,} bytes")
    return 0


def cmd_log_call(args: argparse.Namespace, say: Say, session: Any = None) -> int:
    """Add a row for a request made by another tool (for example ``gh`` or ``kaggle``)."""
    usage_log(Path(args.root)).append(args.method, args.url, args.status, args.bytes, now_utc())
    say(f"logged {args.method} {args.url} {args.status} {args.bytes}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cancerpulse", description=__doc__)
    parser.add_argument("--version", action="version", version=f"cancerpulse {__version__}")
    parser.add_argument("--root", default=".", help="the repository folder (default: .)")
    parser.add_argument(
        "--since", default=default_since(), help="count calls in the usage log from this time"
    )
    parser.add_argument("--min-interval", type=float, default=MIN_INTERVAL)
    parser.add_argument(
        "--lock-file", default=None, help="the shared lock (else $WIKIMEDIA_LOCK_FILE)"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("get", help="save one URL under data/interim/pages/")
    p.add_argument("url")
    p.add_argument("--out", required=True, help="file name under data/interim/pages/")
    p.add_argument("--accept", default=None, help="an Accept header, for example text/html")
    p.set_defaults(func=cmd_get)

    p = sub.add_parser("get-list", help="save several URLs from a name<TAB>url file")
    p.add_argument("list")
    p.add_argument("--accept", default=None)
    p.set_defaults(func=cmd_get_list)

    p = sub.add_parser("wdqs-probe", help="one small query to the Wikidata Query Service")
    p.set_defaults(func=cmd_wdqs_probe)

    p = sub.add_parser("topics", help="build the topic set")
    p.add_argument("--seed", default="data/topics/seed.csv")
    p.set_defaults(func=cmd_topics)

    p = sub.add_parser("review", help="the topic review: the sheet, then its answers applied")
    p.add_argument("step", choices=["sheet", "apply"])
    p.add_argument("--sheet", default="data/interim/review/topic_review_v1.xlsx")
    p.add_argument("--version", type=int, default=1, help="the topic set's version")
    p.set_defaults(func=cmd_review)

    p = sub.add_parser("backfill", help="daily views and totals from 2015-07-01 (resumable)")
    p.add_argument("step", choices=["totals", "views", "titles", "check"])
    p.add_argument("--series", default="data/topics/v1/series.csv")
    p.add_argument("--code-selected-only", default=None, help="a topics.csv: ICD-chosen items only")
    p.add_argument("--projects-from", default=None, help="a languages.csv: totals for all of them")
    p.add_argument("--end", required=True, help="the last full day")
    p.add_argument("--agent", default="user", choices=["user", "automated", "spider"])
    p.set_defaults(func=cmd_backfill)

    p = sub.add_parser("shift", help="the step in views around a day (no requests)")
    p.add_argument("--day", default="2026-06-20")
    p.add_argument("--end", required=True, help="the backfill's last day")
    p.add_argument("--languages", default="data/topics/languages.csv")
    p.add_argument("--series", default=None, help="also sum these series per Wikipedia")
    p.set_defaults(func=cmd_shift)

    p = sub.add_parser("country", help="the thin country table (no requests)")
    p.add_argument("step", choices=["extract", "coverage"])
    p.add_argument("--last", default=None, help="the last day to extract (default: newest file)")
    p.add_argument("--series", default="data/topics/v1/series.csv")
    p.add_argument("--topics", default="data/topics/v1/topics.csv")
    p.set_defaults(func=cmd_country)

    p = sub.add_parser("pilot", help="one step of the pilot")
    p.add_argument(
        "step", choices=["views", "redirects", "redirect-views", "moves", "dp", "summary"]
    )
    p.add_argument("--topics", default="data/topics/topics.csv")
    p.add_argument("--titles", default="data/interim/topics/titles.csv")
    p.add_argument("--end", default="2026-12-03", help="the last day to fetch")
    p.add_argument("--days", default="2026-02-04,2026-10-15,2026-12-03", help="country files")
    p.add_argument(
        "--sample",
        default="Breast cancer,Lung cancer,Colorectal cancer,Chemotherapy,Mammography",
        help="English articles whose redirects are fetched",
    )
    p.add_argument("--cap", type=int, default=60, help="calls at most for redirect views or moves")
    p.set_defaults(func=cmd_pilot)

    p = sub.add_parser("calendar-sample", help="the calendar sample from saved pages")
    p.add_argument("--retrieved", default="2026-12-04", help="the day the pages were read")
    p.set_defaults(func=cmd_calendar_sample)

    p = sub.add_parser("calendar", help="the calendar for the whole span, from saved pages")
    p.add_argument("--retrieved", default="2026-12-04", help="the day the pages were read")
    p.add_argument("--end", required=True, help="the last day of the span")
    p.set_defaults(func=cmd_calendar)

    p = sub.add_parser("tables", help="build the release tables (no requests)")
    p.add_argument("--topic-dir", default="data/topics/v1")
    p.add_argument("--end", required=True, help="the last day of the span")
    p.set_defaults(func=cmd_tables)

    p = sub.add_parser("validate", help="check the built tables")
    p.add_argument("--end", required=True, help="the last day of the span")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("release", help="build or check the release pack (nothing uploaded)")
    p.add_argument("step", choices=["build", "check", "kaggle", "card"])
    p.add_argument("--version", default="0.1.0")
    p.add_argument("--pack", default=None, help="the pack folder (default: data/build/release)")
    p.add_argument("--topic-dir", default="data/topics/v1")
    p.add_argument("--end", default=None, help="the last day of the span (build)")
    p.add_argument("--raw", action="store_true", help="also check the raw files' names")
    p.add_argument("--previous", default=None, help="the last version's pack (carry-over)")
    p.add_argument("--final", action="store_true", help="the card for release (no DRAFT)")
    p.add_argument("--assets", default="assets", help="the tracked covers")
    p.add_argument("--kaggle-owner", default="obadakraishan")
    p.add_argument("--kaggle-description", default="docs/kaggle-description.md")
    p.set_defaults(func=cmd_release)

    p = sub.add_parser("cover", help="draw the covers from the tables (needs matplotlib)")
    p.add_argument("--end", required=True, help="the last day of the span")
    p.add_argument("--ridges", type=int, default=cover.RIDGES)
    p.add_argument("--font-dir", default="data/interim/fonts/Inter-4.1")
    p.add_argument("--assets", default="assets")
    p.set_defaults(func=cmd_cover)

    p = sub.add_parser("update", help="fetch the days after the last one stored")
    p.add_argument("--series", default="data/topics/v1/series.csv")
    p.add_argument("--through", required=True, help="the last full day to fetch")
    p.add_argument("--dry-run", action="store_true", help="say what it would fetch; no requests")
    p.add_argument("--cap-analytics", type=int, default=None, help="Analytics calls at most")
    p.add_argument("--cap-action", type=int, default=None, help="Action API calls at most")
    p.add_argument("--max-bytes", type=int, default=None, help="bytes received at most")
    p.set_defaults(func=cmd_update)

    p = sub.add_parser("renames", help="rename checks for late series, within a call cap")
    p.add_argument("--series", default="data/topics/v1/series.csv")
    p.add_argument("--end", required=True, help="the backfill's last day")
    p.add_argument("--cap", type=int, default=500, help="Action API calls at most")
    p.add_argument("--core-only", action="store_true", help="only the core Wikipedias' series")
    p.add_argument(
        "--day",
        default=datetime.now(timezone.utc).date().isoformat(),
        help="the day of the check (names the raw folder)",
    )
    p.set_defaults(func=cmd_renames)

    p = sub.add_parser("log-call", help="log a request another tool made")
    p.add_argument("method")
    p.add_argument("url")
    p.add_argument("status", type=int)
    p.add_argument("bytes", type=int)
    p.set_defaults(func=cmd_log_call)
    return parser


def main(argv: Sequence[str] | None = None, say: Say = print, session: Any = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args, say, session))
    except SourceBlocked as exc:
        say(f"stopped: {exc}")
        return 3
    except (CallCapReached, StoreGone) as exc:
        say(f"stopped: {exc}")
        return 4


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
