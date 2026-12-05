from __future__ import annotations

from datetime import date

import pytest

from cancerpulse import backfill, update
from tests.conftest import FakeResponse

START = date(2015, 7, 1)


def items(days):
    return [{"granularity": "daily", "access": "all-access", "agent": "user",
             "timestamp": f"{d:%Y%m%d}00", "views": 4} for d in days]  # fmt: skip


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
