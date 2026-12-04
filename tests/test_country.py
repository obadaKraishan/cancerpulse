from __future__ import annotations

import json
from datetime import date

from cancerpulse import country

ROWS7 = (
    "United States\tUS\ten.wikipedia\t1\tBreast_cancer\tQ128581\t412\n"
    "Germany\tDE\tde.wikipedia\t2\tBrustkrebs\tQ128581\t95.0\n"
    "United States\tUS\ten.wikipedia\t3\tOther\tQ1\t5000\n"
    "bad line\n"
)
ROWS6 = "GB\ten.wikipedia\t1\tBreast_cancer\tQ128581\t120\n"


def test_read_day_keeps_the_set_and_counts_the_file(tmp_path):
    path = tmp_path / "2026-11-29.tsv"
    path.write_text(ROWS7)
    table, stats = country.read_day(path, {"Q128581"}, date(2026, 11, 29))
    rows = table.to_pylist()
    assert [(r["project"], r["country"], r["views_dp"]) for r in rows] == [
        ("en.wikipedia", "US", 412),
        ("de.wikipedia", "DE", 95),
    ]
    assert rows[0]["date"] == date(2026, 11, 29) and rows[0]["page_id"] == 1
    assert stats["rows_read"] == 3 and stats["rows_skipped"] == 1
    assert stats["countries_published"] == 2 and stats["min_views_dp_in_file"] == 95.0


def test_read_day_reads_the_six_column_layout(tmp_path):
    path = tmp_path / "x.tsv"
    path.write_text(ROWS6)
    table, _ = country.read_day(path, {"Q128581"}, date(2024, 1, 1))
    assert table.to_pylist()[0]["country"] == "GB"


def test_extract_resumes_records_missing_days_and_reads_later_sources(tmp_path):
    a, b, out = tmp_path / "a", tmp_path / "b", tmp_path / "out"
    a.mkdir()
    b.mkdir()
    (a / "2026-11-01.tsv").write_text(ROWS7)
    (a / "2026-11-02.tsv").write_text("")  # empty: look further
    (b / "2026-11-02.tsv").write_text(ROWS6)
    said = []
    tally = country.extract(
        [a, b], {"Q128581"}, date(2026, 11, 1), date(2026, 11, 3), out, said.append
    )
    assert tally == {"read": 2, "no_file": 1}
    assert json.loads((out / "2026-11-03.json").read_text()) == {"day": "2026-11-03", "file": False}
    assert json.loads((out / "2026-11-02.json").read_text())["source"] == "b"
    again = country.extract([a, b], {"Q128581"}, date(2026, 11, 1), date(2026, 11, 3), out)
    assert again == {"skipped": 2, "no_file": 1}
    more = country.extract([a, b], {"Q128581", "Q1"}, date(2026, 11, 1), date(2026, 11, 1), out)
    assert more == {"read": 1}  # a larger set reads the day again

    table = country.load(out, {("Q128581", "en.wikipedia")})
    assert table.num_rows == 2  # US on day 1, GB on day 2
    cov = country.coverage(table, {("Q128581", "en.wikipedia"), ("Q2", "fr.wikipedia")},
                           {"Q128581": "cancer"}, country.day_stats(out))  # fmt: skip
    assert cov["days"] == 3 and cov["days_with_file"] == 2
    assert cov["days_without_file"] == ["2026-11-03"]
    assert cov["series_with_any_row_ever"] == 1 and cov["topics_with_any_row_ever"] == 1
    assert cov["series_with_any_row_by_kind"] == {"cancer": 1}
    assert cov["min_views_dp"] == 120 and cov["rows_at_or_below_threshold"] == 0
    assert cov["series_with_a_row_per_day"]["max"] == 1


def test_load_of_nothing_is_an_empty_table(tmp_path):
    assert country.load(tmp_path).num_rows == 0
    assert country.find_file([tmp_path], date(2026, 1, 1)) is None
