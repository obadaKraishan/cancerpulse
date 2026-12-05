"""Every rule of the validator, broken one at a time on invented tables."""

from __future__ import annotations

from datetime import date

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import pytest

from cancerpulse import schema, tables, validate
from tests.test_tables import END, START, world  # noqa: F401 - the fixture


@pytest.fixture
def built(world):  # noqa: F811
    raw, build, topic_dir, cal = world
    tables.build_all(topic_dir, raw, build, cal, END, START, say=lambda m: None)
    out = build / "tables"
    assert validate.check(out, END)["problems"] == []
    return out


def edit(folder, name, change):
    path = folder / f"{name}.parquet"
    t = pq.read_table(path)
    pq.write_table(change(t), path)


def col(t, name, values, type_=None):
    i = t.column_names.index(name)
    return t.set_column(i, t.schema.field(i), pa.array(values, type_ or t.schema.field(i).type))


def first_row_set(name, value):
    def change(t):
        values = t[name].to_pylist()
        values[0] = value
        return col(t, name, values)

    return change


CASES = [
    ("schema", "totals_daily", lambda t: t.drop_columns(["views_automated"]),
     "totals_daily: schema differs from the release schema"),
    ("people column", "calendar", lambda t: t.append_column("person", pa.array(["x"])),
     "column 'person' looks like it holds people"),
    ("model", "series", first_row_set("title", ""), "series row 0:"),
    ("series not topic", "series", first_row_set("qid", "Q99"), "series: items that are not topics"),
    ("topic without series", "topics",
     lambda t: pa.concat_tables([t, t.slice(0, 1).set_column(
         0, "qid", pa.array(["Q77"]))]), "topics: items without any series"),
    ("language rows outside series", "views_language_daily", first_row_set("qid", "Q3"),
     "views_language_daily: rows for series not in series"),
    ("dates outside", "totals_daily", first_row_set("date", date(2014, 1, 1)),
     "totals_daily: dates outside"),
    ("empty counts", "totals_daily", first_row_set("views", None), "totals_daily: empty counts"),
    ("negative counts", "views_language_daily", first_row_set("views", -1),
     "views_language_daily: negative counts"),
    ("threshold column", "views_country_daily", first_row_set("release_threshold", 50),
     "release_threshold is not 90 everywhere"),
    ("country rows outside series", "views_country_daily", first_row_set("project", "fr.wikipedia"),
     "views_country_daily: rows for series not in series"),
    ("Wikipedia without totals", "totals_daily",
     lambda t: t.filter(pc.not_equal(t["project"], "de.wikipedia")),
     "totals_daily: Wikipedias of the series without totals"),
    ("a day without a total", "totals_daily",
     lambda t: t.filter(pc.invert(pc.and_(pc.equal(t["project"], "en.wikipedia"),
                                          pc.equal(t["date"], pa.scalar(date(2015, 7, 4)))))),
     "totals_daily: no total for en.wikipedia on 2015-07-04"),
    ("negative automated", "totals_daily", first_row_set("views_automated", -5),
     "totals_daily: negative automated counts"),
    ("calendar topic", "calendar", first_row_set("topics", "Q1|Q404"),
     "calendar: a topic that is not in topics"),
]  # fmt: skip


@pytest.mark.parametrize(("name", "table", "change", "message"), CASES, ids=[c[0] for c in CASES])
def test_each_rule_fails(built, name, table, change, message):
    edit(built, table, change)
    problems = validate.check(built, END)["problems"]
    assert any(message in p for p in problems), problems


def test_many_days_without_totals_are_counted(built):
    def keep_one_english_day(t):
        en = pc.equal(t["project"], "en.wikipedia")
        first = pc.equal(t["date"], pa.scalar(date(2015, 7, 1)))
        return t.filter(pc.or_(pc.invert(en), first))

    edit(built, "totals_daily", keep_one_english_day)
    problems = validate.check(built, END)["problems"]
    assert any("series-days without a total in all" in p for p in problems), problems


def test_known_gaps_allow_a_listed_day_and_refuse_a_stale_one(built, tmp_path):
    no_day = lambda t: t.filter(pc.invert(pc.and_(pc.equal(t["project"], "en.wikipedia"),  # noqa: E731
                                                  pc.equal(t["date"], pa.scalar(date(2015, 7, 4))))))  # fmt: skip
    edit(built, "totals_daily", no_day)
    gaps = tmp_path / "known_gaps.csv"
    gaps.write_text("table,project,date,source_answer,asked_again\n"
                    "totals_daily,en.wikipedia,2015-07-04,none,404\n"
                    "totals_daily,de.wikipedia,2015-07-05,none,404\n")  # fmt: skip
    problems = validate.check(built, END, known_gaps=gaps)["problems"]
    assert problems == ["known_gaps: de.wikipedia on 2015-07-05 is listed as a gap but has a total"]
    assert validate.read_known_gaps(None) == set()


def test_schemas_are_the_release_schemas():
    assert set(schema.ARROW) == set(schema.TABLES) == set(schema.KEYS)
