from __future__ import annotations

from datetime import date, timedelta

import pytest

from cancerpulse import shift

DAY = date(2026, 6, 20)


def flat(before: int, after: int, day: date = DAY, span: int = 60) -> dict[date, int]:
    out = {}
    for i in range(-span, span):
        d = day + timedelta(days=i)
        out[d] = before if d < day else after
    return out


def test_step_is_the_ratio_of_medians():
    assert shift.step(flat(100, 80), DAY) == pytest.approx(0.8)
    assert shift.step(flat(0, 80), DAY) is None
    short = {d: v for d, v in flat(100, 80).items() if d >= DAY - timedelta(days=5)}
    assert shift.step(short, DAY) is None


def test_year_before_handles_29_february():
    assert shift.year_before(date(2024, 2, 29)) == date(2023, 2, 28)
    assert shift.year_before(DAY) == date(2025, 6, 20)


def test_measure_reports_user_automated_and_season():
    user = {"en.wikipedia": {**flat(100, 90, shift.year_before(DAY)), **flat(100, 80)}}
    automated = {"en.wikipedia": {**flat(10, 10, shift.year_before(DAY)), **flat(10, 30)}}
    out = shift.measure(user, automated, DAY)
    en = out["per_wikipedia"]["en.wikipedia"]
    assert en["user"]["step"] == pytest.approx(0.8)
    assert en["user"]["step_year_before"] == pytest.approx(0.9)
    assert en["user"]["step_net_of_season"] == pytest.approx(0.8889, abs=1e-4)
    assert en["automated"]["step"] == pytest.approx(3.0)
    assert en["automated_share"] == {"before": pytest.approx(10 / 110, abs=1e-4),
                                     "after": pytest.approx(30 / 110, abs=1e-4)}  # fmt: skip
    total = out["sum_of_wikipedias_with_both_agents"]
    assert total["wikipedias"] == 1 and total["user"]["step"] == pytest.approx(0.8)
    assert out["user_step_net_of_season_below_0_95"] == 1


def test_measure_without_automated():
    out = shift.measure({"de.wikipedia": flat(5, 5)}, {}, DAY)
    assert "automated" not in out["per_wikipedia"]["de.wikipedia"]
    assert out["user_step_net_of_season_median"] is None
    assert shift.summed([{DAY: 1}, {DAY: 2}]) == {DAY: 3}
