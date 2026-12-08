"""The weekly update on invented stores: the window it plans, and the day check (did the last
day come back for every call, for none or for some?). No test sends a request."""

from __future__ import annotations

import json
from datetime import date, timedelta

import pyarrow.compute as pc
import pyarrow.parquet as pq
import pytest

from cancerpulse import backfill, cli, lock, tables, update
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


def api(until, totals_until=None, early=(), early_until=None):
    """An Analytics API that has published the days up to ``until`` (its totals up to
    ``totals_until``); the titles in ``early`` are answered as if only ``early_until`` was."""

    def handler(method, url, params, headers):
        first, last = (date(int(x[:4]), int(x[4:6]), int(x[6:8])) for x in url.split("/")[-2:])
        there = until
        if "/aggregate/" in url:
            there = totals_until or until
        elif url.split("/")[-4] in early:
            there = early_until
        return FakeResponse(200, {"items": items(span(first, min(last, there)), BUSY)})

    return handler


def run(make_client, raw, series, through, handler, said=None):
    client, session = make_client(handler)
    out = update.run(client, raw, raw.parent / "build", series, through,
                     say=(said.append if said is not None else lambda m: None),
                     core=["en.wikipedia"])  # fmt: skip
    return out, session


def test_plan_and_run_fetch_only_new_days(make_client, tmp_path):
    raw, build = tmp_path / "raw", tmp_path / "build"
    s1 = backfill.Series("Q1", "en.wikipedia", "A")
    s2 = backfill.Series("Q2", "en.wikipedia", "B")  # added later: never fetched
    backfill.write_gz(backfill.views_path(raw, START, date(2015, 7, 10), "en.wikipedia", "Q1"),
                      {"status": 200, "body": {"items": items([START])}})  # fmt: skip
    p = update.plan(raw, [s1, s2], date(2015, 7, 14), ["en.wikipedia"])
    assert p == {"last_day": "2015-07-10", "window": "2015-07-11_2015-07-14", "days": 4,
                 "series": 2, "series_never_fetched": 1, "calls_views": 2,
                 "calls_totals": 1, "calls_automated": 1}  # fmt: skip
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
