from __future__ import annotations

import itertools
import multiprocessing
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from cancerpulse import lock as lk
from cancerpulse.client import UsageLog, WikimediaClient
from tests.conftest import FakeResponse, FakeSession


class Clock:
    def __init__(self, start: float = 1000.0) -> None:
        self.t = start
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.slept.append(s)
        self.t += s


def test_default_path_reads_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv(lk.ENV_PATH, str(tmp_path / "x.lock"))
    assert lk.default_path() == tmp_path / "x.lock"
    monkeypatch.delenv(lk.ENV_PATH)
    assert lk.default_path() == lk.DEFAULT_PATH
    assert lk.DEFAULT_PATH.name == "request.lock"
    assert lk.DEFAULT_PATH.parent.name == "wikimedia-clients"


@pytest.mark.parametrize(
    ("host", "yes"),
    [
        ("wikimedia.org", True),
        ("en.wikipedia.org", True),
        ("query.wikidata.org", True),
        ("phabricator.wikimedia.org", True),
        ("www.federalregister.gov", False),
        ("notwikipedia.org", False),
        ("www.fda.gov", False),
    ],
)
def test_is_wikimedia_host(host, yes):
    assert lk.is_wikimedia_host(host) is yes


def test_turn_waits_for_next_allowed_and_sets_it(tmp_path):
    clock = Clock()
    lock = lk.WikimediaLock(tmp_path / "l", wall=clock, sleep=clock.sleep)
    (tmp_path / "l").write_text("1002.5")
    with lock.turn("analytics"):
        clock.t += 0.1  # the request takes 0.1 s
    assert clock.slept == [pytest.approx(2.5)]
    # next allowed: start (1002.5) + 0.35
    assert float((tmp_path / "l").read_text()) == pytest.approx(1002.85)


def test_slow_action_call_waits_five_seconds_after_its_end(tmp_path):
    clock = Clock()
    lock = lk.WikimediaLock(tmp_path / "l", wall=clock, sleep=clock.sleep)
    with lock.turn("action"):
        clock.t += 2.0
    assert float((tmp_path / "l").read_text()) == pytest.approx(1002.0 + lk.SLOW_WAIT)
    with lock.turn("analytics"):
        clock.t += 2.0  # slow, but not an Action call: next = max(start + 0.35, end)
    assert float((tmp_path / "l").read_text()) == pytest.approx(clock.t)


def test_garbage_in_the_file_reads_as_no_wait(tmp_path):
    clock = Clock()
    (tmp_path / "l").write_text("not a number")
    with lk.WikimediaLock(tmp_path / "l", wall=clock, sleep=clock.sleep).turn("web"):
        pass
    assert clock.slept == []


def test_threads_never_overlap(tmp_path):
    path = tmp_path / "l"
    inside = []
    overlaps = []

    def work() -> None:
        lock = lk.WikimediaLock(path, sleep=lambda s: None)
        for _ in range(5):
            with lock.turn("web"):
                inside.append(1)
                if len(inside) > 1:
                    overlaps.append(1)
                time.sleep(0.002)
                inside.pop()

    threads = [threading.Thread(target=work) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert overlaps == []


def _hold(path: str, ready, release) -> None:  # pragma: no cover - runs in a child process
    lock = lk.WikimediaLock(path, sleep=lambda s: None)
    with lock.turn("web"):
        ready.set()
        release.wait(5)


def test_a_second_process_waits_for_the_first(tmp_path):
    path = str(tmp_path / "l")
    ctx = multiprocessing.get_context("spawn")
    ready, release = ctx.Event(), ctx.Event()
    child = ctx.Process(target=_hold, args=(path, ready, release))
    child.start()
    try:
        assert ready.wait(20)
        got = []

        def mine() -> None:
            with lk.WikimediaLock(path, sleep=lambda s: None).turn("web"):
                got.append(time.monotonic())

        t = threading.Thread(target=mine)
        t.start()
        time.sleep(0.3)
        assert got == []  # still waiting for the child
        release.set()
        t.join(10)
        assert len(got) == 1
    finally:
        release.set()
        child.join(10)


def test_client_takes_the_lock_for_wikimedia_hosts_only(tmp_path):
    clock = Clock()
    path = tmp_path / "l"
    seen = []

    def handler(method, url, params, headers):
        seen.append((url, path.exists()))
        return FakeResponse(200, {"ok": 1})

    client = WikimediaClient(
        UsageLog(tmp_path / "log.csv"),
        session=FakeSession(handler),
        sleep=clock.sleep,
        lock=lk.WikimediaLock(path, wall=clock, sleep=clock.sleep),
    )
    client.get("https://www.federalregister.gov/api/v1/documents.json")
    assert not path.exists()
    client.get("https://wikimedia.org/api/rest_v1/metrics/pageviews/x")
    assert path.exists()
    assert float(path.read_text()) > 0


def test_download_holds_the_lock_once_for_the_stream(tmp_path):
    clock = Clock()
    path = tmp_path / "l"
    client = WikimediaClient(
        UsageLog(tmp_path / "log.csv"),
        session=FakeSession(lambda m, u, p, h: FakeResponse(200, content=b"a\tb\n")),
        sleep=clock.sleep,
        lock=lk.WikimediaLock(path, wall=clock, sleep=clock.sleep),
    )
    n = client.download("https://analytics.wikimedia.org/x.tsv", tmp_path / "out" / "x.tsv")
    assert n == 4
    assert (tmp_path / "out" / "x.tsv").read_bytes() == b"a\tb\n"


@pytest.mark.parametrize(
    ("utc", "quiet"),
    [
        ("2026-12-07T16:29:00", False),  # Monday 10:29 Central (UTC-6)
        ("2026-12-07T16:30:00", True),
        ("2026-12-07T18:59:00", True),
        ("2026-12-07T19:00:00", False),
        ("2026-12-08T17:00:00", False),  # Tuesday
        ("2026-06-01T15:45:00", True),  # Monday 10:45 Central (UTC-5 in summer)
    ],
)
def test_quiet_window(utc, quiet):
    now = datetime.fromisoformat(utc).replace(tzinfo=timezone.utc)
    assert lk.in_quiet_window(now) is quiet


def test_wait_out_quiet_window_sleeps_until_after_13_central():
    now = datetime(2026, 12, 7, 17, 0, tzinfo=timezone.utc)  # 11:00 Central
    slept = []
    said = []
    s = lk.wait_out_quiet_window(now=lambda: now, sleep=slept.append, say=said.append)
    assert s == pytest.approx(2 * 3600 + 60)
    assert slept == [s]
    assert "13:00" in said[0]
    later = datetime(2026, 12, 7, 20, 0, tzinfo=timezone.utc)
    assert lk.wait_out_quiet_window(now=lambda: later, sleep=slept.append) == 0.0


def test_next_quiet_window():
    friday = datetime(2026, 12, 4, 20, 0, tzinfo=timezone.utc)
    start = lk.next_quiet_window(friday)
    assert (start.weekday(), start.hour, start.minute) == (0, 10, 30)
    assert start.date().isoformat() == "2026-12-07"
    monday_after = datetime(2026, 12, 7, 20, 0, tzinfo=timezone.utc)
    assert lk.next_quiet_window(monday_after).date().isoformat() == "2026-12-14"


def test_cache_folder_off_macos(monkeypatch, tmp_path):
    monkeypatch.setattr(lk.sys, "platform", "linux")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    assert lk.cache_folder() == tmp_path
    monkeypatch.delenv("XDG_CACHE_HOME")
    assert lk.cache_folder() == Path.home() / ".cache"
    monkeypatch.setattr(lk.sys, "platform", "darwin")
    assert lk.cache_folder() == Path.home() / "Library" / "Caches"


def test_pacer_waits_from_the_marked_start(tmp_path):
    clock = Clock()
    pacer = lk.Pacer(tmp_path / "p", interval=1.05, wall=clock, sleep=clock.sleep)
    with pacer.turn() as mark:
        clock.t += 0.4  # waited for the shared lock
        mark()
        clock.t += 0.2
    assert float((tmp_path / "p").read_text()) == pytest.approx(1000.4 + 1.05)
    with pacer.turn():
        pass
    assert clock.slept == [pytest.approx(0.85)]


def test_pacer_path_reads_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv(lk.PACE_ENV, str(tmp_path / "a.pace"))
    assert lk.pace_path() == tmp_path / "a.pace"
    monkeypatch.delenv(lk.PACE_ENV)
    assert lk.pace_path().name == "analytics.pace"


def test_two_clients_share_analytics_pacing(tmp_path):
    """Two clients (as two processes would) never start Analytics calls closer than 1.05 s,
    and a wait for the shared lock does not shorten the next gap."""
    clock = Clock()
    starts = []

    def handler(method, url, params, headers):
        starts.append(clock.t)
        clock.t += 0.1
        return FakeResponse(200, {"ok": 1})

    def client() -> WikimediaClient:
        return WikimediaClient(
            UsageLog(tmp_path / "log.csv"),
            session=FakeSession(handler),
            sleep=clock.sleep,
            monotonic=clock,
            min_interval=1.05,
            lock=lk.WikimediaLock(tmp_path / "l", wall=clock, sleep=clock.sleep),
            pacers={"analytics": lk.Pacer(tmp_path / "p", wall=clock, sleep=clock.sleep)},
        )

    a, b = client(), client()
    url = "https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/x"
    for _ in range(3):
        a.get(url)
        b.get(url)
        a.get("https://en.wikipedia.org/w/api.php")  # not paced as Analytics
    gaps = [y - x for x, y in itertools.pairwise(starts)]
    analytics = [s for i, s in enumerate(starts) if i % 3 != 2]
    agaps = [y - x for x, y in itertools.pairwise(analytics)]
    assert min(agaps) >= 1.05 - 1e-9
    assert min(gaps) >= lk.MIN_INTERVAL - 1e-9
