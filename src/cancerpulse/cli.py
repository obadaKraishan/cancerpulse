"""The ``cancerpulse`` command line.

Every command that sends requests builds one :class:`~cancerpulse.client.WikimediaClient` whose
budget starts from the calls already in the usage log since ``--since`` (by default
``$CANCERPULSE_SINCE``, else midnight UTC today), so caps hold across commands.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cancerpulse import __version__, topics, wikidata
from cancerpulse.client import (
    Budget,
    CallCapReached,
    SourceBlocked,
    UsageLog,
    WikimediaClient,
    now_utc,
)

MIN_INTERVAL = 1.05  # seconds between request starts: at most about 57 requests a minute
ENV_SINCE = "CANCERPULSE_SINCE"

Say = Callable[[str], None]


def default_since() -> str:
    env = os.environ.get(ENV_SINCE)
    if env:
        return env
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00Z")


def usage_log(root: Path) -> UsageLog:
    return UsageLog(root / "data" / "usage_log.csv")


def make_client(args: argparse.Namespace, session: Any = None) -> WikimediaClient:
    log = usage_log(Path(args.root))
    budget = Budget.from_log(log.rows(), args.since)
    return WikimediaClient(log, budget=budget, session=session, min_interval=args.min_interval)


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
    except CallCapReached as exc:
        say(f"stopped: {exc}")
        return 4


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
