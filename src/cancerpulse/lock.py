"""One request at a time to Wikimedia from every project on this computer.

Several projects on the maintainer's computer call Wikimedia's servers. They share one lock
file, so that only one request is in flight at a time whatever the project, and so that the
pacing holds across processes:

- the file's path is ``$WIKIMEDIA_LOCK_FILE``, else :data:`DEFAULT_PATH`:
  ``~/Library/Caches/wikimedia-clients/request.lock`` on macOS, elsewhere
  ``$XDG_CACHE_HOME/wikimedia-clients/request.lock`` or ``~/.cache/wikimedia-clients/request.lock``
  (the same rule as ChatTagCite's client);
- a request is sent only while holding an advisory ``flock`` on the file, and the lock is held
  for that one request;
- the file holds the wall-clock time before which the next request may not start; a request
  waits for it, and afterwards sets it to its own start plus :data:`MIN_INTERVAL` seconds (or
  :data:`SLOW_WAIT` seconds after its end, when an Action API call took longer than
  :data:`SLOW_SECONDS`, as the Robot policy asks after an expensive call).

Each project keeps its own, slower pacing inside this (CancerPulse: at least 1.05 s between
Analytics calls).

Batches also stay out of a quiet window: Mondays from 10:30 to 13:00 US Central time, when
another project's weekly job calls the Analytics API (:func:`in_quiet_window`).
"""

from __future__ import annotations

import contextlib
import os
import sys
import time
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import IO
from zoneinfo import ZoneInfo

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows has no flock; the lock is then a no-op
    fcntl = None  # type: ignore[assignment]

ENV_PATH = "WIKIMEDIA_LOCK_FILE"
#: The least time between the starts of any two requests, across processes and projects.
MIN_INTERVAL = 0.35
#: After an Action API call longer than SLOW_SECONDS, the next request waits SLOW_WAIT seconds.
SLOW_SECONDS = 1.0
SLOW_WAIT = 5.0
#: Families of requests that are MediaWiki Action API calls.
ACTION_FAMILIES = frozenset({"action", "wikidata"})

WIKIMEDIA_DOMAINS = (
    "wikipedia.org", "wikimedia.org", "wikidata.org", "mediawiki.org", "wiktionary.org",
    "wikibooks.org", "wikinews.org", "wikiquote.org", "wikisource.org", "wikiversity.org",
    "wikivoyage.org", "wikifunctions.org", "wmcloud.org", "toolforge.org",
)  # fmt: skip

CENTRAL = ZoneInfo("America/Chicago")
#: Monday (weekday 0), 10:30 to 13:00 Central time.
QUIET_DAY = 0
QUIET_START = (10, 30)
QUIET_END = (13, 0)


def cache_folder() -> Path:
    """The user's cache folder: ``~/Library/Caches`` on macOS, else ``$XDG_CACHE_HOME`` or
    ``~/.cache``."""
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches"
    env = os.environ.get("XDG_CACHE_HOME")
    return Path(env) if env else Path.home() / ".cache"


#: The same file as ChatTagCite's client uses (its ``default_lock_file``): the projects must
#: share it to take turns.
LOCK_DIR = "wikimedia-clients"
LOCK_NAME = "request.lock"
DEFAULT_PATH = cache_folder() / LOCK_DIR / LOCK_NAME


def default_path() -> Path:
    env = os.environ.get(ENV_PATH)
    return Path(env).expanduser() if env else DEFAULT_PATH


def is_wikimedia_host(host: str) -> bool:
    host = host.lower().split(":", 1)[0]
    return any(host == d or host.endswith("." + d) for d in WIKIMEDIA_DOMAINS)


def next_allowed(fh: IO[str]) -> float:
    fh.seek(0)
    try:
        return float(fh.read().strip() or 0)
    except ValueError:
        return 0.0


def set_next_allowed(fh: IO[str], when: float) -> None:
    fh.seek(0)
    fh.truncate()
    fh.write(f"{when:.3f}")
    fh.flush()


class WikimediaLock:
    """The shared lock file. ``with lock.turn(family):`` around one request."""

    def __init__(
        self,
        path: Path | str | None = None,
        wall: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.path = Path(path) if path is not None else default_path()
        self.wall = wall
        self.sleep = sleep
        self.waited = 0.0

    @contextlib.contextmanager
    def turn(self, family: str) -> Iterator[None]:
        """Hold the lock for one request: wait for the shared pacing, then record when the next
        request may start."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a+", encoding="utf-8") as fh:
            if fcntl is not None:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                wait = next_allowed(fh) - self.wall()
                if wait > 0:
                    self.waited += wait
                    self.sleep(wait)
                start = self.wall()
                try:
                    yield
                finally:
                    end = self.wall()
                    nxt = start + MIN_INTERVAL
                    if family in ACTION_FAMILIES and end - start > SLOW_SECONDS:
                        nxt = end + SLOW_WAIT
                    set_next_allowed(fh, max(nxt, end))
            finally:
                if fcntl is not None:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


PACE_ENV = "CANCERPULSE_PACE_FILE"
#: CancerPulse's own Analytics pacing, shared by all of its processes (at least 1.05 s apart).
ANALYTICS_INTERVAL = 1.05


def pace_path() -> Path:
    env = os.environ.get(PACE_ENV)
    return Path(env).expanduser() if env else cache_folder() / "cancerpulse" / "analytics.pace"


class Pacer:
    """This project's pacing for one family of calls across all of its processes.

    A small file holds the wall-clock time before which the next call of the family may start.
    ``with pacer.turn() as mark:`` waits for it and holds the file's ``flock`` for the length of
    the call; ``mark()`` records the moment the call really starts, and the next may start
    ``interval`` seconds after it. Take the pacer before the shared Wikimedia lock, never after.
    """

    def __init__(
        self,
        path: Path | str | None = None,
        interval: float = ANALYTICS_INTERVAL,
        wall: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.path = Path(path) if path is not None else pace_path()
        self.interval = interval
        self.wall = wall
        self.sleep = sleep

    @contextlib.contextmanager
    def turn(self) -> Iterator[Callable[[], None]]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a+", encoding="utf-8") as fh:
            if fcntl is not None:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                wait = next_allowed(fh) - self.wall()
                if wait > 0:
                    self.sleep(wait)
                started = [self.wall()]

                def mark() -> None:
                    started[0] = self.wall()

                try:
                    yield mark
                finally:
                    set_next_allowed(fh, started[0] + self.interval)
            finally:
                if fcntl is not None:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def in_quiet_window(now: datetime | None = None) -> bool:
    """True on Mondays from 10:30 to 13:00 Central time (``now`` aware, default: the clock)."""
    local = (now or datetime.now(timezone.utc)).astimezone(CENTRAL)
    if local.weekday() != QUIET_DAY:
        return False
    return QUIET_START <= (local.hour, local.minute) < QUIET_END


def quiet_window_end(now: datetime | None = None) -> datetime:
    """When the quiet window containing ``now`` ends (13:00 Central that day)."""
    local = (now or datetime.now(timezone.utc)).astimezone(CENTRAL)
    return local.replace(hour=QUIET_END[0], minute=QUIET_END[1], second=0, microsecond=0)


def wait_out_quiet_window(
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    sleep: Callable[[float], None] = time.sleep,
    say: Callable[[str], None] = print,
) -> float:
    """Sleep until the quiet window is over, if it has begun; returns the seconds slept."""
    current = now()
    if not in_quiet_window(current):
        return 0.0
    end = quiet_window_end(current)
    seconds = max((end - current).total_seconds(), 0.0) + 60.0
    say(f"quiet window (Mondays 10:30-13:00 Central): pausing until {end:%H:%M} Central")
    sleep(seconds)
    return seconds


def next_quiet_window(now: datetime | None = None) -> datetime:
    """The start of the next quiet window at or after ``now`` (for messages)."""
    local = (now or datetime.now(timezone.utc)).astimezone(CENTRAL)
    days = (QUIET_DAY - local.weekday()) % 7
    start = (local + timedelta(days=days)).replace(
        hour=QUIET_START[0], minute=QUIET_START[1], second=0, microsecond=0
    )
    if start < local and not in_quiet_window(local):
        start += timedelta(days=7)
    return start
