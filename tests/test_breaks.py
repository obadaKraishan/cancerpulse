from __future__ import annotations

import json

import pytest

from cancerpulse import breaks


def shift_file(folder, day, topics=True):
    data = {
        "per_wikipedia": {
            p: {"user": {"step": s, "step_year_before": 1.0, "step_net_of_season": s},
                "automated_share": {"before": 0.2, "after": 0.3}}
            for p, s in (("ca.wikipedia", 0.67), ("de.wikipedia", 0.99), ("en.wikipedia", 0.97))
        },
        "sum_of_wikipedias_with_both_agents": {"user": {"step_net_of_season": 0.98}},
    }  # fmt: skip
    if topics:
        data["topic_series_sum"] = {"per_wikipedia": {"ca.wikipedia": {"user": {
            "step": 0.5, "step_year_before": 0.95, "step_net_of_season": 0.53}}}}  # fmt: skip
    (folder / f"shift_{day}.json").write_text(json.dumps(data))


def test_rows_and_summary(tmp_path):
    for day in breaks.DATES:
        shift_file(tmp_path, day)
    rows = breaks.rows(tmp_path)
    assert len(rows) == 3 * 3
    ca = next(r for r in rows if r["project"] == "ca.wikipedia" and r["date"] == "2026-06-20")
    assert ca["topic_series_step_net_of_season"] == 0.53 and "T442233" in ca["sources"]
    de = next(r for r in rows if r["project"] == "de.wikipedia")
    assert de["topic_series_step"] is None
    s = breaks.summary(rows)["2026-06-20"]
    assert s["median"] == 0.97 and s["below"] == 1 and s["lowest"][0] == ("ca.wikipedia", 0.67)
    text = breaks.csv_bytes(rows).decode()
    assert text.splitlines()[0] == ",".join(c for c, _ in breaks.COLUMNS)
    assert ",," in text  # no topic step for de: an empty cell, not 0


def test_rows_need_the_topic_series(tmp_path):
    for day in breaks.DATES:
        shift_file(tmp_path, day, topics=False)
    with pytest.raises(ValueError, match="--series"):
        breaks.rows(tmp_path)


def test_summary_of_an_even_count():
    rows = [{"date": "2025-03-15", "project": p, "totals_step_net_of_season": v,
             "topic_series_step_net_of_season": None}
            for p, v in (("a", 0.9), ("b", 1.0))]  # fmt: skip
    assert breaks.summary(rows)["2025-03-15"]["median"] == pytest.approx(0.95)
