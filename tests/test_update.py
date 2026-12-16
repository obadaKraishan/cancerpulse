"""The weekly update on invented stores: the window it plans, and the day check (did the last
day come back for every call, for none or for some?). No test sends a request."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import pyarrow.compute as pc
import pyarrow.parquet as pq
import pytest
import requests

from cancerpulse import backfill, cli, lock, tables, update
from cancerpulse.client import Budget
from tests.conftest import FakeResponse, FakeSession

START = date(2015, 7, 1)
FIRST_END = date(2015, 7, 10)  # the store's first window runs from START to here
DAY = date(2015, 7, 14)  # the day a run asks through
ONE = timedelta(days=1)
WINDOW = (FIRST_END + ONE, DAY)  # the window that run fetches
BUSY = 30  # views a day of a series the check judges (20 or more the day before)


def items(days, views=4):
    return [{"granularity": "daily", "access": "all-access", "agent": "user",
             "timestamp": f"{d:%Y%m%d}00", "views": views} for d in days]  # fmt: skip


def span(first, last):
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def call(*back, views=BUSY):
    """One call's answer: ``views`` on the days ``back`` days before DAY (0 is DAY itself)."""
    return {DAY - timedelta(days=b): views for b in back}


ALL = call(0, 1, 2)  # the day, the day before and the day before that
NO_DAY = call(1, 2)  # read on the two days before, without the day


def test_chain_end():
    a = (START, date(2015, 7, 10))
    assert update.chain_end([]) is None
    assert update.chain_end([a]) == date(2015, 7, 10)
    assert update.chain_end([a, (date(2015, 7, 11), date(2015, 7, 14))]) == date(2015, 7, 14)
    assert update.chain_end([a, (date(2015, 7, 13), date(2015, 7, 14))]) == date(2015, 7, 10)


def test_chain_end_stops_at_a_day_the_api_had_not_published():
    a, b = (START, date(2015, 7, 10)), (date(2015, 7, 11), date(2015, 7, 14))
    assert update.chain_end([a, b], {b: date(2015, 7, 13)}) == date(2015, 7, 13)
    assert update.chain_end([a, b], {b: date(2015, 7, 10)}) == date(2015, 7, 10)  # covers none
    again = (date(2015, 7, 14), date(2015, 7, 15))  # the next run's window
    assert update.chain_end([a, b, again], {b: date(2015, 7, 13)}) == date(2015, 7, 15)
    assert update.chain_end([a], {a: date(2015, 6, 30)}) is None


# --- the day check on invented calls ------------------------------------------------------


def test_every_call_returned_the_day():
    got = update.day_check([ALL] * 40, DAY)
    assert got["verdict"] == "every" and got["failed"] == []
    assert (got["calls"], got["calls_with_the_day"], got["first_call_with_the_day"]) == (40, 40, 0)
    assert (got["calls_judged"], got["of_them_with_the_day"]) == (40, 40)
    assert (got["share"], got["share_a_day_back"]) == (1.0, 1.0)
    assert got["longest_streak_without_the_day"] == 0 and got["day"] == "2015-07-14"


def test_no_call_returned_the_day():
    got = update.day_check([NO_DAY] * 40, DAY)
    assert got["verdict"] == "none" and got["failed"] == []
    assert (got["calls_with_the_day"], got["first_call_with_the_day"]) == (0, None)
    assert (got["share"], got["share_a_day_back"]) == (0.0, 1.0)
    assert got["longest_streak_without_the_day"] == 40


def test_a_run_that_started_before_the_day_was_published():
    got = update.day_check([NO_DAY] * 8 + [ALL] * 32, DAY)
    assert got["verdict"] == "some" and got["first_call_with_the_day"] == 8
    assert got["failed"] == ["the whole run", "calls in a row without the day"]
    assert (got["calls_judged"], got["of_them_with_the_day"], got["share"]) == (40, 32, 0.8)


def test_six_calls_in_a_row_are_caught_and_five_are_not():
    def run(k):
        return update.day_check([ALL] * 500 + [NO_DAY] * k + [ALL] * 500, DAY)

    five, six = run(5), run(6)
    assert five["verdict"] == "every" and five["longest_streak_without_the_day"] == 5
    assert six["verdict"] == "some" and six["failed"] == ["calls in a row without the day"]
    assert update.DAY_CHECK_MAX_STREAK == 5


def test_a_tenth_that_returned_the_day_too_rarely():
    """Every other call of a quarter of one tenth lacks the day: no long streak, and 2.5% of
    the run, but 25 points under in that tenth."""
    calls = [ALL] * 800
    for i in range(240, 280, 2):
        calls[i] = NO_DAY
    got = update.day_check(calls, DAY)
    assert got["verdict"] == "some" and got["failed"] == ["tenth 4"]
    assert got["longest_streak_without_the_day"] == 1 and got["share"] == 0.975
    assert got["lowest_tenth"] == {"tenth": 4, "calls_judged": 80, "of_them_with_the_day": 60,
                                   "share": 0.75, "share_a_day_back": 1.0, "under": 0.25}  # fmt: skip


def test_small_series_count_for_nothing():
    """A series with a few views the day before often has none on the day: it is not judged,
    however many of them come in a row."""
    small = call(1, 2, views=3)
    got = update.day_check([ALL] * 30 + [small] * 30, DAY)
    assert got["verdict"] == "every" and (got["calls"], got["calls_judged"]) == (60, 30)
    assert got["longest_streak_without_the_day"] == 0
    assert update.day_check([ALL] * 30 + [NO_DAY] * 30, DAY)["verdict"] == "some"
    at_the_floor = call(1, 2, views=update.DAY_CHECK_MIN_VIEWS)
    assert update.day_check([ALL] * 30 + [at_the_floor] * 6, DAY)["verdict"] == "some"


def test_a_day_listed_with_no_views_is_a_returned_day():
    """The API lists a day with 0 views when only automated traffic reached the page: the day
    is published. And a series listed with 0 views the day before is not judged."""
    listed = {DAY: 0, DAY - ONE: BUSY, DAY - 2 * ONE: BUSY}
    got = update.day_check([listed] * 40, DAY)
    assert got["verdict"] == "every" and got["of_them_with_the_day"] == 40
    quiet = {DAY - ONE: 0, DAY - 2 * ONE: 0}
    got = update.day_check([ALL] * 30 + [quiet] * 30, DAY)
    assert got["verdict"] == "every" and got["calls_judged"] == 30


def test_each_call_is_judged_against_its_own_day_before():
    """The share is set against the same share one day back: pages read on and off pass when
    they were as often off the day before, and fail when they were not."""
    off_the_day_before = call(0, 2)  # read two days before and on the day, not in between
    usual = update.day_check(([ALL] * 8 + [NO_DAY, off_the_day_before]) * 10, DAY)
    assert usual["verdict"] == "every"
    assert (usual["share"], usual["share_a_day_back"]) == (0.8889, 0.9)
    late = update.day_check(([ALL] * 9 + [NO_DAY]) * 10, DAY)
    assert late["verdict"] == "some" and late["failed"] == ["the whole run"]
    assert (late["share"], late["share_a_day_back"]) == (0.9, 1.0)


def test_a_small_run_is_judged_by_the_streak_alone():
    calls = [ALL, NO_DAY, ALL, NO_DAY, ALL, NO_DAY, ALL, ALL, ALL, ALL]  # 30% without the day
    got = update.day_check(calls, DAY)
    assert got["verdict"] == "every" and got["lowest_tenth"] is None
    assert update.day_check([NO_DAY] * 6 + [ALL] * 4, DAY)["verdict"] == "some"


def test_no_calls():
    got = update.day_check([], DAY)
    assert got["verdict"] == "no calls" and got["calls"] == 0 and got["share"] is None


def test_one_verdict_for_every_kind_of_call():
    def of(*verdicts):
        return {str(i): {"verdict": v} for i, v in enumerate(verdicts)}

    assert update.overall(of("every", "every", "no calls")) == "every"
    assert update.overall(of("none", "none")) == "none"
    assert update.overall(of("every", "none")) == "some"
    assert update.overall(of("some", "every")) == "some"
    assert update.overall(of("no calls")) == "no calls" and update.overall({}) == "no calls"


def test_the_messages_give_the_counts_and_what_to_do():
    none = {"day": "2015-07-14", "window": "2015-07-11_2015-07-14", "verdict": "none",
            "published_through": "2015-07-13",
            "groups": {"views": update.day_check([NO_DAY] * 40, DAY),
                       "totals": update.day_check([], DAY)}}  # fmt: skip
    text = update.not_published_message(none)
    assert text.startswith("Wikimedia had not published 2015-07-14 when this run asked for it")
    assert ("Of the 40 series with 20 or more views the day before, 0 returned 2015-07-14 "
            "(0.0%; one day back: 100.0%); most in a row without it: 40 (at most 5 pass).") in text  # fmt: skip
    assert "Wikipedias' totals" not in text  # a kind without calls is left out
    assert ("count as fetched through 2015-07-13 only "
            "(data/raw/unpublished/2015-07-11_2015-07-14.json)") in text  # fmt: skip
    assert text.endswith("it asks for the days from 2015-07-14 again.")
    some = {**none, "verdict": "some",
            "groups": {"views": update.day_check([NO_DAY] * 8 + [ALL] * 32, DAY)}}  # fmt: skip
    text = update.not_published_message(some)
    assert text.startswith("Wikimedia was publishing 2015-07-14 while this run was going on")
    assert "Not passed: the whole run, calls in a row without the day." in text
    assert update.day_check_line(some) == (
        "day check: 2015-07-14 came back for some calls only (of the calls with 20 or more "
        "views the day before: 32 of 40 series); the answers count as fetched through 2015-07-13"
    )
    nothing = {**none, "verdict": "no calls", "groups": {}}
    assert update.day_check_line(nothing) == "day check: no stored answer asked for 2015-07-14"


# --- runs on invented stores --------------------------------------------------------------


def stored(raw, n, end=FIRST_END):
    """``n`` busy series of one Wikipedia and its totals, fetched from START to ``end``."""
    series = [backfill.Series(f"Q{i}", "en.wikipedia", f"T{i}") for i in range(1, n + 1)]
    body = {"items": items(span(START, end), BUSY)}
    for s in series:
        backfill.write_gz(backfill.views_path(raw, START, end, s.project, s.qid),
                          {"status": 200, "body": body})  # fmt: skip
    for agent in ("user", "automated"):
        backfill.write_gz(backfill.totals_path(raw, START, end, "en.wikipedia", agent),
                          {"status": 200, "body": body})  # fmt: skip
    return series


QUIET = 3  # views a day of an old title: a redirect with a few readers, never judged


def api(until, totals_until=None, early=(), early_until=None, quiet=(), refused=()):
    """An Analytics API that has published the days up to ``until`` (its totals up to
    ``totals_until``); the titles in ``early`` are answered as if only ``early_until`` was,
    those in ``quiet`` with QUIET views a day, and those in ``refused`` with HTTP 400."""

    def handler(method, url, params, headers):
        first, last = (date(int(x[:4]), int(x[4:6]), int(x[6:8])) for x in url.split("/")[-2:])
        there, views = until, BUSY
        if "/aggregate/" in url:
            there = totals_until or until
        else:
            title = url.split("/")[-4]
            if title in refused:
                return FakeResponse(400, {"detail": "bad request"})
            if title in early:
                there = early_until
            if title in quiet:
                views = QUIET
        return FakeResponse(200, {"items": items(span(first, min(last, there)), views)})

    return handler


def run(make_client, raw, series, through, handler, said=None, old_titles=(), budget=None):
    client, session = make_client(handler, budget=budget)
    out = update.run(client, raw, raw.parent / "build", series, through,
                     say=(said.append if said is not None else lambda m: None),
                     core=["en.wikipedia"], old_titles=old_titles)  # fmt: skip
    return out, session


def old_title(raw, qid="Q1", title="Old1", end=FIRST_END):
    """An old title of the series ``qid``, fetched from START to ``end`` as the backfill does."""
    backfill.write_gz(
        backfill.old_title_path(raw, START, end, "en.wikipedia", qid, title),
        {"status": 200, "body": {"items": items(span(START, end), QUIET)}},
    )
    return update.OldTitle(qid, "en.wikipedia", title)


def rows_of(series):
    return [{"qid": s.qid, "project": s.project, "title": s.title, "core": "1"} for s in series]


def joined(old, *more):
    """The renames file's joins for one old title (``more``: the same row listed again)."""
    found = tables.Renames()
    found.joins[(old.qid, old.project)] = [
        tables.Rename(old.title, moved, Path("unused")) for moved in (date(2015, 7, 5), *more)
    ]
    return found


def language(raw, series, end, renames, out):
    """``views_language_daily`` of the store as it is, as {(qid, day): views}."""
    tables.build_language(raw, rows_of(series), backfill.window_folders(raw), end, out, renames,
                          lambda m: None, backfill.window_cover(raw))  # fmt: skip
    return {(r["qid"], r["date"]): r["views"] for r in pq.read_table(out).to_pylist()}


def test_plan_and_run_fetch_only_new_days(make_client, tmp_path):
    raw, build = tmp_path / "raw", tmp_path / "build"
    s1 = backfill.Series("Q1", "en.wikipedia", "A")
    s2 = backfill.Series("Q2", "en.wikipedia", "B")  # added later: never fetched
    backfill.write_gz(backfill.views_path(raw, START, date(2015, 7, 10), "en.wikipedia", "Q1"),
                      {"status": 200, "body": {"items": items([START])}})  # fmt: skip
    p = update.plan(raw, [s1, s2], date(2015, 7, 14), ["en.wikipedia"])
    # A is asked for the new days; B and the two totals, never fetched, for the whole span
    assert p == {"last_day": "2015-07-10", "window": "2015-07-11_2015-07-14", "days": 4,
                 "series": 2, "series_never_fetched": 1, "calls_views": 2,
                 "calls_totals": 1, "calls_automated": 1, "old_titles": 0,
                 "calls_old_titles": 0, "old_titles_from": None, "calls": 4,
                 "windows": {"2015-07-01_2015-07-14": 3, "2015-07-11_2015-07-14": 1}}  # fmt: skip
    client, session = make_client(api(DAY))
    out = update.run(client, raw, build, [s1, s2], date(2015, 7, 14), say=lambda m: None,
                     core=["en.wikipedia"])  # fmt: skip
    urls = [c[1] for c in session.calls]
    assert any("/B/daily/2015070100/2015071400" in u for u in urls)  # the whole span for B
    assert any("/A/daily/2015071100/2015071400" in u for u in urls)
    assert any("/aggregate/en.wikipedia/all-access/user/" in u for u in urls)
    assert any("/aggregate/en.wikipedia/all-access/automated/" in u for u in urls)
    assert out["views"]["done"] == 1 and out["new_series"]["done"] == 1
    assert out["day_check"]["verdict"] == "every"
    again = update.plan(raw, [s1, s2], date(2015, 7, 14))
    assert again["days"] == 0 and again["calls_views"] == 0


def test_merged_values_overrides_and_finds_gaps(tmp_path):
    raw = tmp_path
    w1, w2 = (START, date(2015, 7, 10)), (date(2015, 7, 11), date(2015, 7, 14))
    path = lambda a, b: backfill.views_path(raw, a, b, "en.wikipedia", "Q1")  # noqa: E731
    backfill.write_gz(path(*w1), {"status": 200, "body": {"items": items([START])}})
    backfill.write_gz(path(*w2), {"status": 404, "body": None})
    values, status, reach = backfill.merged_values(raw, [w1, w2], path)
    assert (values, status, reach) == ({START: 4}, 200, date(2015, 7, 14))
    w3 = (date(2015, 7, 20), date(2015, 7, 21))
    backfill.write_gz(path(*w3), {"status": 200, "body": None})
    with pytest.raises(backfill.Gap):
        backfill.merged_values(raw, [w1, w2, w3], path)
    assert backfill.window_folders(raw) == [w1, w2, w3]


def test_a_run_goes_on_when_every_call_got_the_day(make_client, tmp_path):
    raw = tmp_path / "raw"
    series = stored(raw, 30)
    said: list[str] = []
    out, _ = run(make_client, raw, series, DAY, api(DAY), said)
    check = out["day_check"]
    assert check["verdict"] == "every" and check["published_through"] == "2015-07-14"
    assert {k: g["verdict"] for k, g in check["groups"].items()} == {
        "views": "every", "totals": "every", "automated": "every"}  # fmt: skip
    assert check["groups"]["views"]["calls_judged"] == 30
    assert said[-1] == (
        "day check: 2015-07-14 came back for every call (of the calls with 20 or more views the "
        "day before: 30 of 30 series, 1 of 1 Wikipedias' totals, 1 of 1 automated totals)"
    )
    assert backfill.window_cover(raw) == {} and not (raw / "unpublished").exists()
    assert update.plan(raw, series, DAY)["days"] == 0


def test_a_run_records_a_day_the_api_had_not_published(make_client, tmp_path):
    raw = tmp_path / "raw"
    series = stored(raw, 30)
    before = {p: p.read_bytes() for p in raw.rglob("*.gz")}
    said: list[str] = []
    out, _ = run(make_client, raw, series, DAY, api(DAY - ONE), said)
    check = out["day_check"]
    assert check["verdict"] == "none" and check["published_through"] == "2015-07-13"
    assert said[-1].startswith("day check: 2015-07-14 came back for no call (")
    assert said[-1].endswith("; the answers count as fetched through 2015-07-13")
    # one record, written once, next to the raw answers; no stored answer changed
    path = backfill.unpublished_path(raw, *WINDOW)
    record = json.loads(path.read_text())
    assert (record["window"], record["asked_through"]) == ("2015-07-11_2015-07-14", "2015-07-14")
    assert (record["published_through"], record["verdict"]) == ("2015-07-13", "none")
    assert record["thresholds"] == {"min_views_the_day_before": 20, "overall_margin": 0.05,
                                    "tenth_margin": 0.10, "min_calls": 20, "max_streak": 5}  # fmt: skip
    assert record["groups"]["views"]["calls_judged"] == 30
    assert path.stat().st_mode & 0o222 == 0
    assert update.record_unpublished(raw, *WINDOW, {**check, "verdict": "x"}) == path
    assert json.loads(path.read_text())["verdict"] == "none"
    assert all(p.read_bytes() == data for p, data in before.items())
    # the window counts only up to the day before, for the next run and for the tables
    cover = backfill.window_cover(raw)
    assert cover == {WINDOW: date(2015, 7, 13)}
    assert update.chain_end(backfill.window_folders(raw), cover) == date(2015, 7, 13)
    views = lambda a, b: backfill.views_path(raw, a, b, "en.wikipedia", "Q1")  # noqa: E731
    _, _, reach = backfill.merged_values(raw, backfill.window_folders(raw), views, cover)
    assert reach == date(2015, 7, 13)
    # the next run asks for the day again
    later = date(2015, 7, 15)
    p = update.plan(raw, series, later, ["en.wikipedia"])
    assert (p["last_day"], p["window"], p["days"]) == ("2015-07-13", "2015-07-14_2015-07-15", 2)
    out, session = run(make_client, raw, series, later, api(later))
    assert out["day_check"]["verdict"] == "every" and len(session.calls) == 32
    assert all(c[1].endswith("/daily/2015071400/2015071500") for c in session.calls)
    values, _, reach = backfill.merged_values(
        raw, backfill.window_folders(raw), views, backfill.window_cover(raw)
    )
    assert reach == later and values[DAY] == BUSY


def test_the_tables_never_write_a_zero_for_a_day_that_was_not_published(make_client, tmp_path):
    raw = tmp_path / "raw"
    series = stored(raw, 30)
    run(make_client, raw, series, DAY, api(DAY - ONE))
    rows = [{"qid": s.qid, "project": s.project, "title": s.title, "core": "1"} for s in series]
    windows, cover = backfill.window_folders(raw), backfill.window_cover(raw)
    quiet, none = (lambda m: None), tables.Renames()
    with pytest.raises(FileNotFoundError, match="never written as zeros: run the update again"):
        tables.build_language(raw, rows, windows, DAY, tmp_path / "v.parquet", none, quiet, cover)
    with pytest.raises(FileNotFoundError, match="no totals up to 2015-07-14"):
        tables.build_totals(raw, ["en.wikipedia"], backfill.window_folders(raw, "totals"), DAY,
                            cover)  # fmt: skip
    # what the record prevents: without it the same answers give the day as 30 zeros
    tables.build_language(raw, rows, windows, DAY, tmp_path / "zeros.parquet", none, quiet)
    t = pq.read_table(tmp_path / "zeros.parquet")
    assert pc.sum(pc.equal(t.filter(pc.equal(t["date"], DAY))["views"], 0)).as_py() == 30
    # up to the published day the tables build
    made = tables.build_language(raw, rows, windows, DAY - ONE, tmp_path / "v.parquet", none,
                                 quiet, cover)  # fmt: skip
    assert {r["last_day"] for r in made} == {date(2015, 7, 13)}
    t = pq.read_table(tmp_path / "v.parquet")
    assert pc.max(t["date"]).as_py() == date(2015, 7, 13) and pc.min(t["views"]).as_py() == BUSY
    totals = tables.build_totals(raw, ["en.wikipedia"], backfill.window_folders(raw, "totals"),
                                 DAY - ONE, cover)  # fmt: skip
    assert pc.max(totals["date"]).as_py() == date(2015, 7, 13)


def test_a_run_stops_when_the_day_arrived_during_the_run(make_client, tmp_path):
    raw = tmp_path / "raw"
    series = stored(raw, 30)
    early = {s.title for s in series[:10]}  # the first ten calls came before the day was there
    out, _ = run(make_client, raw, series, DAY, api(DAY, early=early, early_until=DAY - ONE))
    check = out["day_check"]
    assert check["verdict"] == "some" and check["published_through"] == "2015-07-13"
    views = check["groups"]["views"]
    assert views["verdict"] == "some" and views["first_call_with_the_day"] == 10
    assert views["failed"] == ["the whole run", "calls in a row without the day"]
    assert check["groups"]["totals"]["verdict"] == "every"
    assert backfill.window_cover(raw) == {WINDOW: date(2015, 7, 13)}
    # every series is asked for the day again, those that had it too
    p = update.plan(raw, series, DAY, ["en.wikipedia"])
    assert (p["window"], p["calls_views"]) == ("2015-07-14_2015-07-14", 30)
    out, session = run(make_client, raw, series, DAY, api(DAY))
    assert out["day_check"]["verdict"] == "every" and len(session.calls) == 32


def test_a_run_steps_back_when_the_day_before_was_not_published_either(make_client, tmp_path):
    raw = tmp_path / "raw"
    series = stored(raw, 30)
    out, _ = run(make_client, raw, series, DAY, api(date(2015, 7, 12)))
    assert out["day_check"]["verdict"] == "none"
    assert out["day_check"]["published_through"] == "2015-07-12"
    assert update.plan(raw, series, DAY)["window"] == "2015-07-13_2015-07-14"


def test_a_second_try_for_the_same_window_sends_nothing(make_client, tmp_path):
    raw = tmp_path / "raw"
    series = stored(raw, 30)
    out, _ = run(make_client, raw, series, DAY, api(FIRST_END))  # no day of the window is out
    assert out["day_check"]["published_through"] == "2015-07-10"
    assert backfill.window_cover(raw) == {WINDOW: FIRST_END}
    said: list[str] = []
    out, session = run(make_client, raw, series, DAY, api(DAY), said)
    check = out["day_check"]
    assert session.calls == [] and check["verdict"] == "asked before"
    assert said == ["day check: the window 2015-07-11_2015-07-14 was asked before, too early; "
                    "no request was sent; the answers count as fetched through 2015-07-10"]  # fmt: skip
    text = update.not_published_message(check)
    assert "a stored answer is never fetched again. No request was sent" in text
    assert text.endswith("A run through a later day asks for the days from 2015-07-11 again.")
    # a run through a later day has a window of its own
    later = date(2015, 7, 15)
    out, session = run(make_client, raw, series, later, api(later))
    assert out["plan"]["window"] == "2015-07-11_2015-07-15" and len(session.calls) == 32
    assert out["day_check"]["verdict"] == "every"


def test_a_total_without_the_day_stops_the_run(make_client, tmp_path):
    raw = tmp_path / "raw"
    series = stored(raw, 30)
    out, _ = run(make_client, raw, series, DAY, api(DAY, totals_until=DAY - ONE))
    check = out["day_check"]
    assert {k: g["verdict"] for k, g in check["groups"].items()} == {
        "views": "every", "totals": "none", "automated": "none"}  # fmt: skip
    assert check["verdict"] == "some" and check["published_through"] == "2015-07-13"
    assert backfill.window_cover(raw) == {WINDOW: date(2015, 7, 13)}


def test_the_whole_span_of_a_new_series_is_recorded_too(make_client, tmp_path):
    raw = tmp_path / "raw"
    series = [*stored(raw, 30), backfill.Series("Q99", "en.wikipedia", "New")]
    out, _ = run(make_client, raw, series, DAY, api(DAY - ONE))
    assert out["new_series"]["done"] == 1 and out["day_check"]["verdict"] == "none"
    assert out["day_check"]["groups"]["views"]["calls"] == 31
    assert backfill.window_cover(raw) == {(START, DAY): date(2015, 7, 13),
                                          WINDOW: date(2015, 7, 13)}  # fmt: skip
    p = update.plan(raw, series, DAY)
    assert (p["window"], p["series_never_fetched"], p["calls_views"]) == (
        "2015-07-14_2015-07-14", 0, 31)  # fmt: skip


def test_a_call_whose_answer_is_not_stored_is_left_out(tmp_path):
    raw = tmp_path / "raw"
    stored(raw, 2)

    def views(qid):
        return lambda a, b: backfill.views_path(raw, a, b, "en.wikipedia", qid)

    backfill.write_gz(views("Q1")(*WINDOW), {"status": 200,
                                             "body": {"items": items(span(*WINDOW), BUSY)}})  # fmt: skip
    check = update.window_check(raw, {"views": [(views("Q1"), WINDOW[0]), (views("Q2"), WINDOW[0])]},
                                *WINDOW)  # fmt: skip
    assert check["groups"]["views"]["calls"] == 1 and check["verdict"] == "every"
    assert check["groups"]["totals"]["verdict"] == "no calls"
    nothing = update.window_check(raw, {}, date(2015, 7, 15), date(2015, 7, 16))
    assert nothing["verdict"] == "no calls" and nothing["published_through"] == "2015-07-16"


# --- every call from its own last stored day: old titles, and a run a cap stopped ------------

A_WEEK = (FIRST_END + ONE, date(2015, 7, 12))  # a weekly window fetched without the old titles


def week_without_old_titles(make_client, raw, n=30):
    """The store after the backfill and one weekly run that asked for no old title."""
    series = stored(raw, n)
    old = old_title(raw)
    run(make_client, raw, series, A_WEEK[1], api(A_WEEK[1]))
    return series, old


def test_an_old_title_is_caught_up_from_the_day_after_its_last_stored_day(make_client, tmp_path):
    raw = tmp_path / "raw"
    series, old = week_without_old_titles(make_client, raw)
    late = (date(2015, 7, 11), DAY)  # the old title's window: from the day after the backfill
    p = update.plan(raw, series, DAY, ["en.wikipedia"], [old])
    assert (p["last_day"], p["window"], p["days"]) == ("2015-07-12", "2015-07-13_2015-07-14", 2)
    assert (p["old_titles"], p["calls_old_titles"], p["old_titles_from"]) == (1, 1, "2015-07-11")
    assert p["windows"] == {"2015-07-11_2015-07-14": 1, "2015-07-13_2015-07-14": 32}
    assert p["calls"] == 33
    out, session = run(make_client, raw, series, DAY, api(DAY, quiet={"Old1"}), old_titles=[old])
    urls = [c[1] for c in session.calls]
    assert len(urls) == 33 and urls[-1].endswith("/Old1/daily/2015071100/2015071400")  # asked last
    assert all(u.endswith("/daily/2015071300/2015071400") for u in urls[:-1])
    assert out["old_titles"] == {"done": 1, "planned": 1, "failures": 0, "stopped": "",
                                 "statuses": {"200": 1}}  # fmt: skip
    # stored as the backfill stores an old title: by the item's id and a hash of the title
    path = backfill.old_title_path(raw, *late, "en.wikipedia", "Q1", "Old1")
    record = backfill.read_gz(path)
    assert path.name.startswith("Q1.old-") and "Old1" not in str(path.relative_to(raw))
    assert {k: v for k, v in record.items() if k != "body"} == {
        "project": "en.wikipedia", "qid": "Q1", "title": "Old1", "start": "2015-07-11",
        "end": "2015-07-14", "agent": "user", "access": "all-access", "status": 200,
        "retrieved": "2026-11-13T15:00:00Z"}  # fmt: skip
    assert sorted(backfill.series_values(record)) == span(*late)
    # the old title is not judged by the day check: the 30 series are
    assert out["day_check"]["verdict"] == "every"
    assert out["day_check"]["groups"]["views"]["calls"] == 30
    # the week after, it asks for the same window as everything else
    week = date(2015, 7, 16)
    p = update.plan(raw, series, week, ["en.wikipedia"], [old])
    assert p["windows"] == {"2015-07-15_2015-07-16": 33} and p["old_titles_from"] == "2015-07-15"
    # and a run on the same day asks for nothing: every call is stored through it
    again = update.plan(raw, series, DAY, ["en.wikipedia"], [old])
    assert (again["calls"], again["windows"], again["old_titles_from"]) == (0, {}, None)


def test_the_tables_join_an_old_title_across_the_backfill_and_a_weekly_window(
    make_client, tmp_path
):
    raw = tmp_path / "raw"
    series, old = week_without_old_titles(make_client, raw)
    # the weekly window holds no answer for the old title: no table is built without it
    with pytest.raises(FileNotFoundError, match=r"no raw answer up to 2015-07-12 for an old "
                       r"title of \('Q1', 'en.wikipedia'\): run the update"):  # fmt: skip
        language(raw, series, A_WEEK[1], joined(old), tmp_path / "v.parquet")
    # up to the old title's last stored day the tables build, as the first release's did
    views = language(raw, series, FIRST_END, joined(old), tmp_path / "v.parquet")
    assert views[("Q1", FIRST_END)] == BUSY + QUIET and views[("Q2", FIRST_END)] == BUSY
    run(make_client, raw, series, DAY, api(DAY, quiet={"Old1"}), old_titles=[old])
    views = language(raw, series, DAY, joined(old), tmp_path / "v.parquet")
    # every day of the renamed series carries its old title, on both sides of every window
    assert {views[("Q1", d)] for d in span(START, DAY)} == {BUSY + QUIET}
    assert {views[("Q2", d)] for d in span(START, DAY)} == {BUSY}
    # an old title the renames file lists twice (moved into the title twice) still counts once
    twice = language(raw, series, DAY, joined(old, date(2015, 7, 8)), tmp_path / "w.parquet")
    assert twice == views and {twice[("Q1", d)] for d in span(START, DAY)} == {BUSY + QUIET}
    # a series that was not renamed is untouched by the old titles' window
    assert tables.old_title_values(
        raw, backfill.window_folders(raw), {}, ("Q1", "en.wikipedia"), joined(old).joins[
            ("Q1", "en.wikipedia")][0], DAY)[DAY] == QUIET  # fmt: skip


def test_a_day_asked_too_early_never_becomes_a_day_without_the_old_titles_views(
    make_client, tmp_path
):
    raw = tmp_path / "raw"
    series, old = week_without_old_titles(make_client, raw)
    before = {p: p.read_bytes() for p in raw.rglob("*.gz")}
    key, rename = ("Q1", "en.wikipedia"), joined(old).joins[("Q1", "en.wikipedia")][0]
    out, _ = run(make_client, raw, series, DAY, api(DAY - ONE, quiet={"Old1"}), old_titles=[old])
    assert out["day_check"]["verdict"] == "none" and out["old_titles"]["done"] == 1
    # one record for each window the run wrote into: the series' and the old title's
    assert backfill.window_cover(raw) == {
        (date(2015, 7, 13), DAY): date(2015, 7, 13),
        (date(2015, 7, 11), DAY): date(2015, 7, 13),
    }
    windows, cover = backfill.window_folders(raw), backfill.window_cover(raw)
    # the old title's answer has no row for the day: the tables refuse it, they add no zero
    with pytest.raises(FileNotFoundError, match=r"for an old title of .* never written as zeros"):
        tables.old_title_values(raw, windows, cover, key, rename, DAY)
    values = tables.old_title_values(raw, windows, cover, key, rename, DAY - ONE)
    assert max(values) == DAY - ONE and values[DAY - ONE] == QUIET
    views = language(raw, series, DAY - ONE, joined(old), tmp_path / "v.parquet")
    assert views[("Q1", DAY - ONE)] == BUSY + QUIET
    # the next run asks the old title for the day again, with everything else
    later = date(2015, 7, 15)
    p = update.plan(raw, series, later, ["en.wikipedia"], [old])
    assert p["windows"] == {"2015-07-14_2015-07-15": 33} and p["old_titles_from"] == "2015-07-14"
    out, session = run(make_client, raw, series, later, api(later, quiet={"Old1"}),
                       old_titles=[old])  # fmt: skip
    assert out["day_check"]["verdict"] == "every"
    assert all(c[1].endswith("/daily/2015071400/2015071500") for c in session.calls)
    cover = backfill.window_cover(raw)
    values = tables.old_title_values(raw, backfill.window_folders(raw), cover, key, rename, later)
    assert values[DAY] == QUIET and values[later] == QUIET
    assert all(p.read_bytes() == data for p, data in before.items())  # no stored answer changed


def test_an_old_title_never_fetched_is_asked_for_the_whole_span(make_client, tmp_path):
    raw = tmp_path / "raw"
    series = stored(raw, 30)
    new = update.OldTitle("Q2", "en.wikipedia", "Old2")  # a rename found at a later check
    p = update.plan(raw, series, DAY, ["en.wikipedia"], [new])
    assert p["old_titles_from"] == "2015-07-01"
    assert p["windows"] == {"2015-07-01_2015-07-14": 1, "2015-07-11_2015-07-14": 32}
    _, session = run(make_client, raw, series, DAY, api(DAY, quiet={"Old2"}), old_titles=[new])
    assert session.calls[-1][1].endswith("/Old2/daily/2015070100/2015071400")


def test_a_failed_old_title_is_named_by_its_id_and_asked_again_the_next_week(make_client, tmp_path):
    raw = tmp_path / "raw"
    series = stored(raw, 30)
    old = old_title(raw)
    said: list[str] = []
    out, _ = run(make_client, raw, series, DAY, api(DAY, refused={"Old1"}), said, [old])
    assert out["old_titles"] == {"done": 0, "planned": 1, "failures": 1, "stopped": "",
                                 "statuses": {}}  # fmt: skip
    assert "old title of en.wikipedia Q1: HTTP 400" in said
    assert not any("Old1" in line for line in said)  # ids and counts only, never a title
    assert "stopped" not in out and out["day_check"]["verdict"] == "every"
    later = date(2015, 7, 15)
    p = update.plan(raw, series, later, ["en.wikipedia"], [old])
    assert p["windows"] == {"2015-07-11_2015-07-15": 1, "2015-07-15_2015-07-15": 32}


def test_a_failed_series_is_named_by_its_id(make_client, tmp_path):
    raw = tmp_path / "raw"
    series = stored(raw, 30)
    said: list[str] = []
    out, _ = run(make_client, raw, series, DAY, api(DAY, refused={"T7"}), said)
    assert out["views"]["failures"] == 1 and "en.wikipedia Q7: HTTP 400" in said
    assert backfill.error_words(ValueError("https://example.org/a/Title")) == "ValueError"
    # only that series is asked again from its own last day
    p = update.plan(raw, series, date(2015, 7, 15), ["en.wikipedia"])
    assert p["last_day"] == "2015-07-10"
    assert p["windows"] == {"2015-07-11_2015-07-15": 1, "2015-07-15_2015-07-15": 31}


def test_after_a_cap_the_series_left_are_asked_from_their_own_last_day(make_client, tmp_path):
    raw = tmp_path / "raw"
    series = stored(raw, 30)
    old = old_title(raw)
    said: list[str] = []
    capped = Budget(caps={"analytics": 12})  # the two totals, then ten of the thirty series
    out, session = run(make_client, raw, series, DAY, api(DAY, quiet={"Old1"}), said, [old],
                       capped)  # fmt: skip
    assert len(session.calls) == 12 and out["views"]["done"] == 10
    assert out["stopped"].startswith("CallCapReached: The analytics call cap (12) is reached.")
    assert out["views"]["stopped"] == out["stopped"] and "old_titles" not in out
    assert "stopped at 10 of 30" in " ".join(said)
    # the ten stored answers got the day; nothing is recorded as asked too early
    assert out["day_check"]["verdict"] == "every" and backfill.window_cover(raw) == {}
    # the window's folder exists, and by folders alone the store would look complete
    assert update.chain_end(backfill.window_folders(raw)) == DAY
    with pytest.raises(FileNotFoundError, match=r"no raw answer up to 2015-07-14 for "
                       r"\('Q11', 'en.wikipedia'\)"):  # fmt: skip
        language(raw, series, DAY, tables.Renames(), tmp_path / "v.parquet")
    # the next run: the stored calls ask only for the new day, the others from their last day
    later = date(2015, 7, 15)
    p = update.plan(raw, series, later, ["en.wikipedia"], [old])
    assert (p["last_day"], p["window"], p["days"]) == ("2015-07-10", "2015-07-11_2015-07-15", 5)
    assert p["windows"] == {"2015-07-11_2015-07-15": 21, "2015-07-15_2015-07-15": 12}
    assert (p["calls_views"], p["calls_old_titles"], p["calls"]) == (30, 1, 33)
    out, session = run(make_client, raw, series, later, api(later, quiet={"Old1"}),
                       old_titles=[old])  # fmt: skip
    urls = [c[1] for c in session.calls]
    assert sum(u.endswith("/daily/2015071100/2015071500") for u in urls) == 21
    assert sum(u.endswith("/daily/2015071500/2015071500") for u in urls) == 12
    assert "stopped" not in out and out["day_check"]["verdict"] == "every"
    assert out["views"] == {"done": 30, "planned": 30, "failures": 0, "stopped": "",
                            "windows": 2}  # fmt: skip
    # every series has every day, the old title's views with them
    views = language(raw, series, later, joined(old), tmp_path / "v.parquet")
    assert {views[("Q1", d)] for d in span(START, later)} == {BUSY + QUIET}
    assert {views[(s.qid, d)] for s in series[1:] for d in span(START, later)} == {BUSY}
    assert update.plan(raw, series, later, ["en.wikipedia"], [old])["calls"] == 0


def test_a_cap_in_the_old_titles_leaves_only_them_for_the_next_run(make_client, tmp_path):
    raw = tmp_path / "raw"
    series = stored(raw, 30)
    old = old_title(raw)
    said: list[str] = []
    out, session = run(make_client, raw, series, DAY, api(DAY), said, [old],
                       Budget(caps={"analytics": 32}))  # fmt: skip
    assert len(session.calls) == 32 and out["views"]["done"] == 30
    assert out["old_titles"]["done"] == 0 and out["stopped"].startswith("CallCapReached")
    assert "old titles: stopped at 0 of 1: The analytics call cap (32) is reached." in " ".join(
        said
    )
    assert out["day_check"]["verdict"] == "every"
    # the series are complete, so their last day stands; the old title alone is left
    p = update.plan(raw, series, DAY, ["en.wikipedia"], [old])
    assert (p["last_day"], p["days"], p["calls"]) == ("2015-07-14", 0, 1)
    assert p["windows"] == {"2015-07-11_2015-07-14": 1}
    with pytest.raises(FileNotFoundError, match="for an old title of"):
        language(raw, series, DAY, joined(old), tmp_path / "v.parquet")
    out, session = run(make_client, raw, series, DAY, api(DAY, quiet={"Old1"}), old_titles=[old])
    assert len(session.calls) == 1 and out["old_titles"]["done"] == 1
    assert "day_check" not in out and "stopped" not in out  # the day was checked by the first run
    views = language(raw, series, DAY, joined(old), tmp_path / "v.parquet")
    assert views[("Q1", DAY)] == BUSY + QUIET


def test_a_cap_in_the_totals_ends_the_calls_there(make_client, tmp_path):
    raw = tmp_path / "raw"
    series = stored(raw, 30)
    out, session = run(
        make_client, raw, series, DAY, api(DAY), budget=Budget(caps={"analytics": 1})
    )
    assert len(session.calls) == 1 and out["stopped"].startswith("CallCapReached")
    assert "views" not in out and out["totals"] == {"200": 1}
    p = update.plan(raw, series, date(2015, 7, 15), ["en.wikipedia"])
    assert p["windows"] == {"2015-07-11_2015-07-15": 31, "2015-07-15_2015-07-15": 1}


# --- the store goes away during a run ---------------------------------------------------------

GONE = "StoreGone: the store cannot be written: the drive may have gone away."
ASKED = 35  # the calls of `every_kind`: 1 whole span, 1 total, 1 automated, 30 series, 2 old titles


def every_kind(raw):
    """A store whose next run makes every kind of call: the series (one never fetched) and the
    old titles."""
    series = [*stored(raw, 30), backfill.Series("Q31", "en.wikipedia", "T31")]
    return series, [old_title(raw), old_title(raw, "Q2", "Old2")]


def calls_of(raw, series, old):
    return update.plan(raw, series, DAY, ["en.wikipedia"], old)["calls"]


def nothing_after(out, call):
    """The stop is in the result, in the kind of call it happened in, and nothing follows it."""
    assert out["stopped"] == GONE and out["next_start"].startswith("the next start asks only the")
    assert "day_check" not in out
    kinds = ["new_series", "totals", "automated", "views", "old_titles"]
    reached = sum(call > last for last in (1, 2, 3, 33))
    assert [k for k in kinds if k in out] == kinds[: reached + 1]


@pytest.mark.parametrize("call", [1, 2, 3, 4, 20, 33, 34, 35])
def test_a_run_stops_when_the_drive_goes_during_a_call(make_client, drive, call):
    series, old = every_kind(drive.raw)
    assert calls_of(drive.raw, series, old) == ASKED
    answers = api(DAY, quiet={"Old1", "Old2"})
    said: list[str] = []
    out, session = run(make_client, drive.raw, series, DAY, drive.during(call, answers), said, old)
    assert len(session.calls) == call  # the call under way, and none after it
    nothing_after(out, call)
    assert said[-1] == "day check: not made, the store cannot be read"
    # the drive is back: the next start asks the call that was not saved and the ones after it
    drive.plug_in()
    assert calls_of(drive.raw, series, old) == ASKED - call + 1
    out, session = run(make_client, drive.raw, series, DAY, answers, old_titles=old)
    assert len(session.calls) == ASKED - call + 1 and "stopped" not in out
    assert calls_of(drive.raw, series, old) == 0


@pytest.mark.parametrize("call", [1, 2, 3, 4, 20, 33, 34, 35])
def test_a_run_makes_no_call_after_the_drive_went_between_two(
    make_client, drive, monkeypatch, call
):
    series, old = every_kind(drive.raw)
    write, written = backfill.write_gz, []

    def then_gone(*args):
        size = write(*args)
        written.append(size)
        if len(written) == call:
            drive.unplug()
        return size

    monkeypatch.setattr(backfill, "write_gz", then_gone)
    out, session = run(make_client, drive.raw, series, DAY, api(DAY), old_titles=old)
    assert len(session.calls) == call and out["stopped"] == GONE and "day_check" not in out
    drive.plug_in()
    assert calls_of(drive.raw, series, old) == ASKED - call


def test_an_old_title_that_fails_with_the_store_there_does_not_stop_the_run(make_client, drive):
    series, old = every_kind(drive.raw)
    answers = api(DAY, quiet={"Old2"})

    def handler(method, url, params, headers):
        if "/Old1/" in url:  # an OSError that says nothing about the store
            raise requests.exceptions.ChunkedEncodingError("cut short")
        return answers(method, url, params, headers)

    out, session = run(make_client, drive.raw, series, DAY, handler, old_titles=old)
    assert len(session.calls) == ASKED and "stopped" not in out
    assert (out["old_titles"]["done"], out["old_titles"]["failures"]) == (1, 1)


def test_a_run_says_so_when_the_network_and_the_drive_go_together(make_client, drive):
    """The refusal ends the calls; the store that went with it is named too."""
    series, old = every_kind(drive.raw)
    answers = api(DAY)

    def handler(method, url, params, headers):
        if not drive.raw.is_dir():
            raise requests.ConnectionError("no route")
        return answers(method, url, params, headers)

    out, session = run(make_client, drive.raw, series, DAY, drive.during(10, handler),
                       old_titles=old)  # fmt: skip
    assert {c[1] for c in session.calls[9:]} == {session.calls[9][1]}  # one call, tried again
    assert out["stopped"] == (
        "SourceBlocked: wikimedia.org kept failing (network) after retries. Also: the store "
        "cannot be written: the drive may have gone away."
    )
    text = update.stopped_message(out["stopped"])
    assert text.startswith("The store could not be written, so the update stopped there (Source")


# --- the command ----------------------------------------------------------------------------


def test_the_command_stops_with_75_and_goes_on_when_the_day_is_out(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "in_quiet_window", lambda: False)
    monkeypatch.setattr(cli, "Pacer", lambda: lock.Pacer(interval=0))
    monkeypatch.setattr(lock, "MIN_INTERVAL", 0)  # the shared lock's own wait between requests
    raw = tmp_path / "data" / "raw"
    (tmp_path / "data" / "build").mkdir(parents=True)
    series = stored(raw, 30)
    listed = tmp_path / "series.csv"
    listed.write_text("qid,project,title,core\n"
                      + "".join(f"{s.qid},{s.project},{s.title},1\n" for s in series))  # fmt: skip

    def command(handler):
        said: list[str] = []
        session = FakeSession(handler)
        code = cli.main(["--root", str(tmp_path), "--min-interval", "0", "update", "--series",
                         str(listed), "--through", DAY.isoformat()],
                        say=said.append, session=session)  # fmt: skip
        return code, said, session

    code, said, session = command(api(DAY - ONE))
    assert code == update.EXIT_DAY_NOT_PUBLISHED == 75 and len(session.calls) == 32
    assert any(line.startswith("day check: 2015-07-14 came back for no call") for line in said)
    assert said[-1].startswith("Wikimedia had not published 2015-07-14 when this run asked")
    assert "No table should be built." in said[-1]
    code, said, session = command(api(DAY))  # later the same day: the day is out
    assert code == 0 and len(session.calls) == 32
    assert all(c[1].endswith("/daily/2015071400/2015071400") for c in session.calls)
    assert any(line.startswith("day check: 2015-07-14 came back for every call") for line in said)
    code, said, session = command(api(DAY))
    assert code == 0 and session.calls == [] and '"days": 0' in said[0]


def command_world(tmp_path, monkeypatch, n=30):
    monkeypatch.setattr(cli, "in_quiet_window", lambda: False)
    monkeypatch.setattr(cli, "Pacer", lambda: lock.Pacer(interval=0))
    monkeypatch.setattr(lock, "MIN_INTERVAL", 0)  # the shared lock's own wait between requests
    raw = tmp_path / "data" / "raw"
    series = stored(raw, n)
    old = old_title(raw)
    listed = tmp_path / "series.csv"
    listed.write_text("qid,project,title,core\n"
                      + "".join(f"{s.qid},{s.project},{s.title},1\n" for s in series))  # fmt: skip
    path = str(backfill.old_title_path(raw, START, FIRST_END, old.project, old.qid, old.title)
               .relative_to(raw))  # fmt: skip
    row = {"qid": old.qid, "project": old.project, "old_title": old.title, "path": path}
    renames = tmp_path / "data" / "build" / "renames" / "renames.json"
    renames.parent.mkdir(parents=True)
    renames.write_text(json.dumps({
        "checked": [[old.qid, old.project, "renamed"]],
        # the same old title twice (moved into the title twice), and one of a series left out
        "joins": [{**row, "moved": "2015-07-05"}, {**row, "moved": "2015-07-08"},
                  {**row, "qid": "Q999", "old_title": "Elsewhere", "moved": "2015-07-05"}],
    }))  # fmt: skip

    def command(handler, *more):
        said: list[str] = []
        session = FakeSession(handler)
        code = cli.main(["--root", str(tmp_path), "--min-interval", "0", "update", "--series",
                         str(listed), "--through", DAY.isoformat(), *more],
                        say=said.append, session=session)  # fmt: skip
        return code, said, session

    return command


def test_the_command_asks_each_old_title_of_the_renames_file_once(tmp_path, monkeypatch):
    command = command_world(tmp_path, monkeypatch)
    code, said, session = command(api(DAY), "--dry-run", "--cap-analytics", "7000")
    assert code == 0 and session.calls == [] and said[1] == "dry run: no request sent"
    planned = json.loads(said[0])
    assert (planned["old_titles"], planned["calls_old_titles"]) == (1, 1)  # two rows, one title
    assert (planned["calls"], planned["cap_analytics"], planned["within_cap"]) == (33, 7000, True)
    code, said, _ = command(api(DAY), "--dry-run", "--cap-analytics", "20")
    assert json.loads(said[0])["within_cap"] is False
    code, said, session = command(api(DAY, quiet={"Old1"}))
    assert code == 0 and len(session.calls) == 33
    assert session.calls[-1][1].endswith("/Old1/daily/2015071100/2015071400")
    assert not any("Old1" in line or "Elsewhere" in line for line in said)


def test_the_command_stops_with_4_when_a_cap_ends_the_calls(tmp_path, monkeypatch):
    command = command_world(tmp_path, monkeypatch)
    code, said, session = command(api(DAY), "--cap-analytics", "12")
    assert code == 4 and len(session.calls) == 12
    assert said[-1].startswith("The update stopped before every call was made (CallCapReached: "
                               "The analytics call cap (12) is reached.")  # fmt: skip
    assert "No table should be built." in said[-1]
    assert "the next run asks every call from the day after its own last stored day" in said[-1]
    code, said, session = command(api(DAY, quiet={"Old1"}))  # the same day, without the cap
    assert code == 0 and len(session.calls) == 21  # the twenty series left and the old title


def test_the_command_stops_with_4_when_a_call_failed(tmp_path, monkeypatch):
    command = command_world(tmp_path, monkeypatch)
    code, said, session = command(api(DAY, refused={"T7", "Old1"}))
    assert code == 4 and len(session.calls) == 33
    assert "en.wikipedia Q7: HTTP 400" in said and "old title of en.wikipedia Q1: HTTP 400" in said
    assert said[-1].startswith("2 calls failed (each is named above by its ids")
    assert "No table should be built" in said[-1]
    assert update.failed_message(1).startswith("1 call failed (")
    code, said, session = command(api(DAY, quiet={"Old1"}))  # the same day: only the two are asked
    assert code == 0 and len(session.calls) == 2


def test_the_command_stops_with_4_when_the_drive_goes_and_then_asks_only_the_rest(
    tmp_path, monkeypatch, drive
):
    command = command_world(tmp_path, monkeypatch)
    answers = api(DAY, quiet={"Old1"})
    code, said, session = command(drive.during(13, answers))
    assert code == 4 and len(session.calls) == 13  # two totals, ten series, and the one not saved
    assert "stopped at 10 of 30: the store cannot be written" in " ".join(said)
    summary = json.loads(next(line for line in said if line.startswith("{")))
    assert summary["stopped"] == summary["views"]["stopped"] == GONE
    assert summary["next_start"] == update.NEXT_START and summary["views"]["done"] == 10
    assert said[-1] == (
        "The store could not be written, so the update stopped there (StoreGone: the store "
        "cannot be written: the drive may have gone away.) No table should be built. The "
        "answers stored before count, each for its own call: once the store is back, the next "
        "start asks only the rest, each call from the day after its own last stored day."
    )
    assert not any("Traceback" in line or "Error" in line for line in said)
    drive.plug_in()
    code, said, session = command(answers)
    assert code == 0 and len(session.calls) == 21  # the twenty series left and the old title
