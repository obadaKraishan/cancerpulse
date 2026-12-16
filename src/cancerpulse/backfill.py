"""The backfill: daily views of every series of a frozen topic set, and each Wikipedia's daily
total views, from 2015-07-01 (the Analytics API's first day) to the last full day.

- **Views:** one per-article call per series (``all-access``, agent ``user``), for the whole
  span. The answer is written once, gzipped and read-only, to
  ``data/raw/views/<start>_<end>/<project>/<qid>.json.gz``: file names carry ids, never titles
  (the drive ignores case).
- **Totals:** one aggregate call per Wikipedia (``all-access``, ``user``, daily) to
  ``data/raw/totals/<start>_<end>/<agent>/<project>.json.gz``: the denominator.
- **Resumable:** a series whose file exists is never fetched again, so a stopped run starts
  where it stopped. A progress file (``progress.json`` next to the run's log) counts what is
  done, what is left, the calls and bytes, and any failure.
- **The store must be there:** before each call, and after any error, the loops check that the
  store's folder (and the progress file's) is still there. When one has gone, they stop at once:
  a call whose answer cannot be saved is never made.
- **Reuse:** a series the pilot already fetched with the same title and span is copied from the
  pilot's file (no request).

Every call goes through :class:`~cancerpulse.client.WikimediaClient` (the shared lock, at least
1.05 s between calls, back-off, the usage log, the session's caps), and the loop pauses in the
Monday quiet window (:func:`cancerpulse.lock.wait_out_quiet_window`).
"""

from __future__ import annotations

import contextlib
import gzip
import hashlib
import json
import re
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from cancerpulse import durable, lock, pageviews
from cancerpulse.client import CallCapReached, SourceBlocked, WikimediaClient, now_utc

START = date(2015, 7, 1)
ACCESS = "all-access"
AGENT = "user"
LATE_START_DAYS = 30
PROGRESS_EVERY = 25
#: What ends a run's calls: a refusal by the source, a cap, or a store that has gone. Any other
#: error belongs to its own call, and the run goes on.
STOPS = (SourceBlocked, CallCapReached, durable.StoreGone)

Say = Callable[[str], None]


def window(start: date, end: date) -> str:
    return f"{start.isoformat()}_{end.isoformat()}"


def views_path(raw: Path, start: date, end: date, project: str, qid: str) -> Path:
    return raw / "views" / window(start, end) / project / f"{qid}.json.gz"


def old_title_path(raw: Path, start: date, end: date, project: str, qid: str, title: str) -> Path:
    """An old title's answer: the item's id and a short hash of the title, never the title."""
    digest = hashlib.sha1(title.encode("utf-8")).hexdigest()[:8]
    return raw / "views" / window(start, end) / project / f"{qid}.old-{digest}.json.gz"


def totals_path(raw: Path, start: date, end: date, project: str, agent: str = AGENT) -> Path:
    return raw / "totals" / window(start, end) / agent / f"{project}.json.gz"


def aggregate_url(project: str, start: date, end: date, agent: str = AGENT) -> str:
    return (
        f"{pageviews.API}/aggregate/{project}/{ACCESS}/{agent}/daily/"
        f"{start:%Y%m%d}00/{end:%Y%m%d}00"
    )


WINDOW_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_(\d{4}-\d{2}-\d{2})$")


def window_folders(raw: Path, folder: str = "views") -> list[tuple[date, date]]:
    """The fetch windows on disk under ``raw/<folder>/``, sorted by start."""
    base = raw / folder
    out = []
    for p in base.iterdir() if base.exists() else []:
        m = WINDOW_RE.match(p.name)
        if m and p.is_dir():
            out.append((date.fromisoformat(m.group(1)), date.fromisoformat(m.group(2))))
    return sorted(out)


#: Windows fetched before the API had published their last days: one record each, written once
#: by the update's day check (``raw/unpublished/<start>_<end>.json``). No raw answer is changed.
UNPUBLISHED = "unpublished"

Cover = dict[tuple[date, date], date]


def unpublished_path(raw: Path, start: date, end: date) -> Path:
    return raw / UNPUBLISHED / f"{window(start, end)}.json"


def window_cover(raw: Path) -> Cover:
    """The windows that do not cover every day they asked for, each with the last day it does
    cover (``published_through`` in its record; the day before its start when it covers none).

    The API answers a range with the days it has, so an answer fetched before a day was
    published looks like one for a page nobody read that day. A window with a record here ends,
    for every reader of the store, at its published day: the days after it count as not
    fetched, never as zeros. A window without a record covers every day to its end."""
    base = raw / UNPUBLISHED
    out: Cover = {}
    for path in sorted(base.glob("*.json")) if base.exists() else []:
        m = WINDOW_RE.match(path.stem)
        if m:
            record = json.loads(path.read_text(encoding="utf-8"))
            out[(date.fromisoformat(m.group(1)), date.fromisoformat(m.group(2)))] = (
                date.fromisoformat(record["published_through"])
            )
    return out


class Gap(ValueError):
    """A series' windows leave days out."""


def merged_values(
    raw: Path,
    windows: list[tuple[date, date]],
    path_of: Callable[[date, date], Path],
    cover: Cover | None = None,
) -> tuple[dict[date, int], int | None, date | None]:
    """Views from every window that holds an answer, the best status (200 over 404) and the
    last day covered. A later window overrides an earlier one on days both hold. A window in
    ``cover`` (:func:`window_cover`) counts only up to its published day. Raises :class:`Gap`
    when the windows found leave days out between START and the last day."""
    cover = cover or {}
    values: dict[date, int] = {}
    status: int | None = None
    covered: list[tuple[date, date]] = []
    for start, end in windows:
        last = min(end, cover.get((start, end), end))
        if last < start:  # fetched before any of its days was published
            continue
        path = path_of(start, end)
        if not path.exists():
            continue
        record = read_record(path)
        status = 200 if 200 in (status, record.get("status")) else record.get("status")
        for d in [d for d in values if start <= d <= last]:
            del values[d]
        values.update({d: v for d, v in series_values(record).items() if d <= last})
        covered.append((start, last))
    if not covered:
        return {}, None, None
    reach = START - timedelta(days=1)
    for start, end in sorted(covered):
        if start > reach + timedelta(days=1):
            raise Gap(f"no answer from {reach + timedelta(days=1)} to {start - timedelta(days=1)}")
        reach = max(reach, end)
    return values, status, reach


def write_gz(path: Path, record: dict[str, Any], root: Path | None = None) -> int:
    """Write one record once, gzipped and read-only, flushed to the drive; returns its size.

    ``root``: the store's root. It must be there (:class:`durable.StoreGone`), so a store that
    was moved or removed during a run is never begun again as an empty one."""
    if root is not None:
        durable.require(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.unlink(missing_ok=True)  # a part left by a stopped run
    with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=6) as fh:
        json.dump(record, fh, ensure_ascii=False, separators=(",", ":"))
    durable.publish(tmp, path, read_only=True)
    return path.stat().st_size


def read_gz(path: Path) -> dict[str, Any]:
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return json.load(fh)


def read_record(path: Path) -> dict[str, Any]:
    """A raw record, gzipped or plain (the pilot's files are plain JSON)."""
    if path.suffix == ".gz":
        return read_gz(path)
    return json.loads(path.read_text(encoding="utf-8"))


def series_values(record: dict[str, Any]) -> dict[date, int]:
    """Views per day in a per-article or aggregate answer (only the days the API listed)."""
    out: dict[date, int] = {}
    for item in (record.get("body") or {}).get("items", []):
        stamp = item["timestamp"]
        out[date(int(stamp[:4]), int(stamp[4:6]), int(stamp[6:8]))] = int(item["views"])
    return out


def error_words(exc: Exception) -> str:
    """An error in a few words for a log line: the HTTP status when there is one, else the
    error's kind. Never its text: a request error's text carries the address it asked, and with
    it a title, and the logs hold ids and counts only."""
    status = getattr(getattr(exc, "response", None), "status_code", None)
    return f"HTTP {status}" if status else type(exc).__name__


@dataclass(frozen=True)
class Series:
    qid: str
    project: str
    title: str


@dataclass
class Progress:
    """The run's progress, written atomically to ``path`` now and then and at the end."""

    path: Path
    window: str
    planned: int
    done: int = 0
    fetched: int = 0
    reused: int = 0
    calls: int = 0
    bytes_written: int = 0
    statuses: Counter[str] = field(default_factory=Counter)
    failures: list[dict[str, Any]] = field(default_factory=list)
    stopped: str = ""

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "window": self.window,
            "planned": self.planned,
            "done": self.done,
            "left": self.planned - self.done,
            "fetched_this_run": self.fetched,
            "reused_from_pilot": self.reused,
            "calls_this_run": self.calls,
            "bytes_written_this_run": self.bytes_written,
            "statuses": dict(sorted(self.statuses.items())),
            "failures": self.failures,
            "stopped": self.stopped,
            "updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        tmp = self.path.with_name(self.path.name + ".part")
        tmp.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
        tmp.replace(self.path)

    def save_if_there(self) -> None:
        """Save at a stop, when the progress file's folder is still there. A stop must end in
        its own words, not in the error of a file that can no longer be written."""
        if durable.there(self.path.parent):
            with contextlib.suppress(OSError):
                self.save()


def pilot_record(pilot_root: Path | None, s: Series, start: date, end: date) -> dict | None:
    """The pilot's answer for this series, when it has the same title and span."""
    if pilot_root is None:
        return None
    path = pilot_root / "pageviews" / s.project / f"{s.qid}.json"
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if (data.get("title"), data.get("start"), data.get("end")) != (
        s.title,
        start.isoformat(),
        end.isoformat(),
    ):
        return None
    return data


def fetch_one(
    client: WikimediaClient,
    raw: Path,
    s: Series,
    start: date,
    end: date,
    pilot_root: Path | None = None,
) -> tuple[str, int, int]:
    """Fetch one series once. Returns the outcome (``exists``, ``reused`` or the HTTP status),
    the bytes written and the calls made."""
    path = views_path(raw, start, end, s.project, s.qid)
    if path.exists():
        return "exists", 0, 0
    old = pilot_record(pilot_root, s, start, end)
    if old is not None:
        record = {**old, "qid": s.qid, "agent": AGENT, "access": ACCESS,
                  "copied_from": "pilot"}  # fmt: skip
        return "reused", write_gz(path, record, raw), 0
    url = pageviews.per_article_url(s.project, s.title, start, end)
    when = now_utc()
    resp = client.get(url)
    if resp.status_code not in (200, 404):
        resp.raise_for_status()
    body = resp.json() if resp.status_code == 200 else None
    record = {
        "project": s.project, "qid": s.qid, "title": s.title, "start": start.isoformat(),
        "end": end.isoformat(), "agent": AGENT, "access": ACCESS, "status": resp.status_code,
        "retrieved": client.last_when or when, "body": body,
    }  # fmt: skip
    return str(resp.status_code), write_gz(path, record, raw), 1


def run_views(
    client: WikimediaClient,
    raw: Path,
    series: list[Series],
    start: date,
    end: date,
    progress_path: Path,
    pilot_root: Path | None = None,
    say: Say = print,
    pause: Callable[[], Any] = lock.wait_out_quiet_window,
) -> Progress:
    """Fetch every series not yet on disk. Stops cleanly on a block, on a cap, and as soon as the
    store's folder or the progress file's is no longer there (``stopped`` in the result)."""
    progress = Progress(progress_path, window(start, end), len(series))
    folders = (raw, progress_path.parent)
    try:
        durable.make(*folders)
        for i, s in enumerate(series, start=1):
            pause()
            durable.require(*folders)
            try:
                outcome, nbytes, calls = fetch_one(client, raw, s, start, end, pilot_root)
            except STOPS:
                raise
            except Exception as exc:  # one bad answer must not stop the run
                durable.require(*folders)  # but a store that has gone must
                progress.failures.append({"qid": s.qid, "project": s.project, "error": str(exc)})
                say(f"{s.project} {s.qid}: {error_words(exc)}")
                continue
            progress.done += 1
            progress.calls += calls
            progress.bytes_written += nbytes
            progress.statuses[outcome] += 1
            progress.fetched += outcome not in ("exists", "reused")
            progress.reused += outcome == "reused"
            if i % PROGRESS_EVERY == 0 or i == len(series):
                save_progress(progress, *folders)
            if i % 500 == 0:
                say(f"{i:,} of {len(series):,} ({progress.fetched:,} fetched this run)")
        save_progress(progress, *folders)
    except STOPS as exc:
        progress.stopped = f"{type(exc).__name__}: {exc}"
        at = progress.done + len(progress.failures)
        if at < len(series):
            s = series[at]
            progress.failures.append({"qid": s.qid, "project": s.project, "error": str(exc)})
        progress.save_if_there()
        say(f"stopped at {at:,} of {len(series):,}: {exc}")
    return progress


def save_progress(progress: Progress, *folders: Path) -> None:
    """Save during a run. An error while ``folders`` are there is the caller's to see; one
    because they have gone is :class:`durable.StoreGone`."""
    durable.require(*folders)
    try:
        progress.save()
    except OSError:
        durable.require(*folders)
        raise


def run_totals(
    client: WikimediaClient,
    raw: Path,
    projects: Iterable[str],
    start: date,
    end: date,
    agent: str = AGENT,
    say: Say = print,
    pause: Callable[[], Any] = lock.wait_out_quiet_window,
) -> dict[str, int]:
    """Each Wikipedia's daily total views for the span, once per Wikipedia. An error ends the
    run (there is no table without every total); it is :class:`durable.StoreGone` when the
    store's folder is no longer there."""
    tally: Counter[str] = Counter()
    durable.make(raw)
    for project in projects:
        path = totals_path(raw, start, end, project, agent)
        if path.exists():
            tally["exists"] += 1
            continue
        pause()
        durable.require(raw)
        try:
            tally[fetch_total(client, raw, project, start, end, agent)] += 1
        except STOPS:
            raise
        except Exception:
            durable.require(raw)
            raise
    say(f"totals ({agent}): {dict(tally)}")
    return dict(tally)


def fetch_total(
    client: WikimediaClient, raw: Path, project: str, start: date, end: date, agent: str
) -> str:
    """Fetch and store one Wikipedia's daily totals. Returns the HTTP status."""
    resp = client.get(aggregate_url(project, start, end, agent))
    if resp.status_code not in (200, 404):
        resp.raise_for_status()
    record = {
        "project": project, "start": start.isoformat(), "end": end.isoformat(),
        "agent": agent, "access": ACCESS, "status": resp.status_code,
        "retrieved": client.last_when, "body": resp.json() if resp.status_code == 200 else None,
    }  # fmt: skip
    write_gz(totals_path(raw, start, end, project, agent), record, raw)
    return str(resp.status_code)


def check_record(record: dict[str, Any], start: date, end: date, agent: str = AGENT) -> list[str]:
    """Problems in one answer: wrong fields, days outside the span, duplicate days."""
    problems = []
    if record.get("status") not in (200, 404):
        problems.append(f"status {record.get('status')}")
    items = (record.get("body") or {}).get("items", [])
    seen = set()
    for item in items:
        if item.get("granularity") != "daily":
            problems.append("granularity")
        if item.get("agent") != agent:
            problems.append("agent")
        if item.get("access") != ACCESS:
            problems.append("access")
        stamp = item.get("timestamp", "")
        try:
            day = date(int(stamp[:4]), int(stamp[4:6]), int(stamp[6:8]))
        except (ValueError, TypeError):
            problems.append("timestamp")
            continue
        if not start <= day <= end:
            problems.append("outside the span")
        if day in seen:
            problems.append("duplicate day")
        seen.add(day)
        views = item.get("views")
        if not isinstance(views, int) or views < 0:
            problems.append("views")
    return sorted(set(problems))


def first_with_views(values: dict[date, int]) -> date | None:
    days = [d for d, v in values.items() if v > 0]
    return min(days) if days else None


def check_views(raw: Path, series: list[Series], start: date, end: date) -> dict[str, Any]:
    """Every series against its answer: present, status, fields, span, late starts (counts)."""
    out: Counter[str] = Counter()
    problems: list[dict[str, Any]] = []
    late: list[dict[str, Any]] = []
    last_day_counts: Counter[str] = Counter()
    nbytes = 0
    titles_differ = 0
    for s in series:
        path = views_path(raw, start, end, s.project, s.qid)
        if not path.exists():
            out["missing"] += 1
            continue
        nbytes += path.stat().st_size
        record = read_gz(path)
        if record.get("title") != s.title:
            titles_differ += 1
        out[f"status_{record.get('status')}"] += 1
        found = check_record(record, start, end)
        if found:
            problems.append({"qid": s.qid, "project": s.project, "problems": found})
        values = series_values(record)
        first = first_with_views(values)
        if values:
            last_day_counts["ends_on_end_day" if max(values) == end else "ends_before"] += 1
        if record.get("status") == 200 and (
            first is None or first > start + timedelta(days=LATE_START_DAYS)
        ):
            late.append(
                {"qid": s.qid, "project": s.project, "first_day": first.isoformat()
                 if first else None, "views": sum(values.values())}
            )  # fmt: skip
    return {
        "series": len(series),
        "outcomes": dict(sorted(out.items())),
        "with_problems": len(problems),
        "problems": problems[:50],
        "late_starts": len(late),
        "late": late,
        "last_day": dict(last_day_counts),
        "raw_bytes_on_disk": nbytes,
        "titles_differ": titles_differ,
    }


def check_totals(raw: Path, projects: list[str], start: date, end: date, agent: str = AGENT):
    out: Counter[str] = Counter()
    not_ending = []
    for project in projects:
        path = totals_path(raw, start, end, project, agent)
        if not path.exists():
            out["missing"] += 1
            continue
        record = read_gz(path)
        out[f"status_{record.get('status')}"] += 1
        if check_record(record, start, end, agent):
            out["with_problems"] += 1
        values = series_values(record)
        if not values or max(values) != end:
            not_ending.append(project)
    return {"projects": len(projects), "outcomes": dict(out), "not_ending_on_end": not_ending}


def title_batches(titles: list[str], most: int = 50, max_chars: int = 4000) -> list[list[str]]:
    """Titles in batches of at most ``most``, whose URL-encoded length stays under
    ``max_chars`` (long titles in some scripts would make the address too long: HTTP 414)."""
    from urllib.parse import quote

    out: list[list[str]] = []
    cur: list[str] = []
    size = 0
    for t in titles:
        n = len(quote(t, safe="")) + 3
        if cur and (len(cur) >= most or size + n > max_chars):
            out.append(cur)
            cur, size = [], 0
        cur.append(t)
        size += n
    if cur:
        out.append(cur)
    return out


def check_titles(
    client: WikimediaClient,
    raw: Path,
    series: list[Series],
    day: date,
    say: Say = print,
) -> dict[str, Any]:
    """Is each title still an article? One ``prop=info`` call per 50 titles per Wikipedia,
    redirects not followed; the answers are written once per Wikipedia, by name."""
    from cancerpulse.wikidata import api_for_project

    by_project: dict[str, list[Series]] = {}
    for s in series:
        by_project.setdefault(s.project, []).append(s)
    tally: Counter[str] = Counter()
    odd: list[dict[str, str]] = []
    for project, items in sorted(by_project.items()):
        path = raw / "titles" / day.isoformat() / f"{project}.json.gz"
        if path.exists():
            pages = read_gz(path)["pages"]
        else:
            pages = {}
            for chunk in title_batches(sorted({s.title for s in items})):
                data = client.action_api(
                    api_for_project(project),
                    {"action": "query", "prop": "info", "titles": "|".join(chunk)},
                )
                query = data.get("query", {})
                norm = {n["from"]: n["to"] for n in query.get("normalized", [])}
                got = {p["title"]: p for p in query.get("pages", [])}
                for t in chunk:
                    p = got.get(norm.get(t, t), {})
                    pages[t] = ("missing" if p.get("missing") or p.get("invalid")
                                else "redirect" if p.get("redirect") else "article")  # fmt: skip
            write_gz(path, {"project": project, "day": day.isoformat(), "pages": pages})
        for s in items:
            state = pages.get(s.title, "missing")
            tally[state] += 1
            if state != "article":
                odd.append({"qid": s.qid, "project": s.project, "state": state})
    say(f"titles: {dict(tally)}")
    return {"titles": dict(tally), "not_articles": odd}
