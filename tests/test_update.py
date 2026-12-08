from __future__ import annotations

from datetime import date, timedelta

import pytest

from cancerpulse import backfill, update
from tests.conftest import FakeResponse

START = date(2015, 7, 1)
DAY = date(2015, 7, 14)  # the day a run asks through
ONE = timedelta(days=1)
BUSY = 30  # views a day of a series the check judges (20 or more the day before)


def items(days):
    return [{"granularity": "daily", "access": "all-access", "agent": "user",
             "timestamp": f"{d:%Y%m%d}00", "views": 4} for d in days]  # fmt: skip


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
    client, session = make_client(lambda m, u, p_, h: FakeResponse(200, {"items": []}))
    out = update.run(client, raw, build, [s1, s2], date(2015, 7, 14), say=lambda m: None,
                     core=["en.wikipedia"])  # fmt: skip
    urls = [c[1] for c in session.calls]
    assert any("/B/daily/2015070100/2015071400" in u for u in urls)  # the whole span for B
    assert any("/A/daily/2015071100/2015071400" in u for u in urls)
    assert any("/aggregate/en.wikipedia/all-access/user/" in u for u in urls)
    assert any("/aggregate/en.wikipedia/all-access/automated/" in u for u in urls)
    assert out["views"]["done"] == 1 and out["new_series"]["done"] == 1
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
