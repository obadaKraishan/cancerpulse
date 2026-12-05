from __future__ import annotations

import zipfile
from datetime import date

import pyarrow.parquet as pq

from cancerpulse import starthere, tables
from tests.test_tables import END, START, world  # noqa: F401 - the fixture


def test_months_run_from_july_2015():
    got = starthere.months(date(2016, 1, 3))
    assert [f"{m:%Y-%m}" for m in got] == [
        "2015-07", "2015-08", "2015-09", "2015-10", "2015-11", "2015-12", "2016-01",
    ]  # fmt: skip


def test_table_sums_months_and_leaves_absent_months_empty(world):  # noqa: F811
    raw, build, topic_dir, cal = world
    tables.build_all(topic_dir, raw, build, cal, END, START, say=lambda m: None)
    rows = starthere.table(build / "tables", END).to_pylist()
    by = {r["qid"]: r for r in rows}
    q1, q2 = by["Q1"], by["Q2"]
    assert rows[0]["qid"] == "Q1"  # the most-read first
    assert (q1["month"], q1["days"], q1["views_en"], q1["views_all_wikipedias"]) == (
        "2015-07", 10, 17, 25,
    )  # fmt: skip
    assert q1["wikipedias_counted"] == 2 and q1["en_wikipedia_total"] == 1000
    assert q1["en_per_million"] == 17000.0
    assert q2["views_en"] is None and q2["views_all_wikipedias"] is None
    assert q2["wikipedias_counted"] == 0 and q2["en_per_million"] is None


def test_workbook_has_fixed_times_and_the_sheets(world, tmp_path):  # noqa: F811
    raw, build, topic_dir, cal = world
    tables.build_all(topic_dir, raw, build, cal, END, START, say=lambda m: None)
    start = starthere.table(build / "tables", END)
    calendar = pq.read_table(build / "tables" / "calendar.parquet")
    a, b = tmp_path / "a.xlsx", tmp_path / "b.xlsx"
    for p in (a, b):
        starthere.write_workbook(p, start, ["Read me", "line"], calendar, [["t", "c"]], END)
    assert a.read_bytes() == b.read_bytes()
    with zipfile.ZipFile(a) as z:
        assert all(i.date_time == (1980, 1, 1, 0, 0, 0) for i in z.infolist())
        core = z.read("docProps/core.xml").decode()
    assert "2015-07-10T00:00:00Z" in core
    from openpyxl import load_workbook

    wb = load_workbook(a, read_only=True)
    assert wb.sheetnames == ["Read me", "Start here", "Columns", "Calendar", "Fields"]
    wb.close()
