from __future__ import annotations

import json
from datetime import date

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pydantic import ValidationError

from cancerpulse import backfill, country, schema, tables, validate
from cancerpulse.events import write_events
from cancerpulse.models import CalendarEvent

START, END = date(2015, 7, 1), date(2015, 7, 10)


def items(days_views):
    return [{"project": "x", "article": "a", "granularity": "daily", "access": "all-access",
             "agent": "user", "timestamp": f"201507{d:02d}00", "views": v}
            for d, v in days_views]  # fmt: skip


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Two topics, three series (one 404), totals, a country extract and a calendar."""
    monkeypatch.setattr(backfill, "START", START)
    monkeypatch.setattr(tables, "LATE_AFTER", date(2015, 7, 3))
    monkeypatch.setattr(country, "FIRST_DAY", START)
    raw, build, topic_dir = tmp_path / "raw", tmp_path / "build", tmp_path / "v1"
    topic_dir.mkdir()
    (topic_dir / "topics.csv").write_text(
        "qid,kind,label_en,en_title,icd10,icd10cm,icd11,wikipedias,few_wikipedias,selected_by,"
        "provenance,model\n"
        "Q1,cancer,breast cancer,Breast cancer,C50,,,2,1,icd10_c,rule_selected,\n"
        "Q2,screening,mammography,Mammography,,,,1,1,seed_list,llm_drafted_human_validated,m\n"
    )
    (topic_dir / "series.csv").write_text(
        "qid,project,title,core\nQ1,en.wikipedia,Breast cancer,1\nQ1,de.wikipedia,Brustkrebs,1\n"
        "Q2,en.wikipedia,Mammography,1\n"
    )
    put = lambda p, q, body, status=200: backfill.write_gz(  # noqa: E731
        backfill.views_path(raw, START, END, p, q),
        {"title": q, "status": status, "body": body},
    )
    put("en.wikipedia", "Q1", {"items": items([(1, 10), (2, 0), (5, 7)])})
    put("de.wikipedia", "Q1", {"items": items([(4, 3)])})
    put("en.wikipedia", "Q2", None, 404)
    for p in ("en.wikipedia", "de.wikipedia"):
        backfill.write_gz(backfill.totals_path(raw, START, END, p),
                          {"status": 200, "body": {"items": items([(d, 100) for d in range(1, 11)])}})  # fmt: skip
    backfill.write_gz(backfill.totals_path(raw, START, END, "en.wikipedia", "automated"),
                      {"status": 200, "body": {"items": items([(d, 30) for d in range(3, 11)])}})  # fmt: skip
    tsv = tmp_path / "dp"
    tsv.mkdir()
    (tsv / "2015-07-05.tsv").write_text(
        "United States\tUS\ten.wikipedia\t1\tBreast_cancer\tQ1\t120\n"
        "Germany\tDE\tfr.wikipedia\t2\tX\tQ1\t300\n"
    )
    country.extract([tsv], {"Q1"}, START, END, build / "country" / "days", say=lambda m: None)
    cal = tmp_path / "events.csv"
    write_events(cal, [CalendarEvent(
        event_id="awareness-month-2015-07-01-x", kind="awareness_month", name="X Month",
        start=date(2015, 7, 1), end=date(2015, 7, 31), country="US", body="b",
        source_url="https://example.gov/x", retrieved=date(2026, 12, 4), topics=("Q1",),
        provenance="human_written")])  # fmt: skip
    renames = build / "renames" / "renames.json"
    renames.parent.mkdir(parents=True)
    old = backfill.old_title_path(raw, START, END, "de.wikipedia", "Q1", "Mammakarzinom")
    backfill.write_gz(old, {"status": 200, "body": {"items": items([(2, 5)])}})
    renames.write_text(json.dumps({
        "checked": [["Q1", "de.wikipedia"]],
        "joins": [{"qid": "Q1", "project": "de.wikipedia", "old_title": "Mammakarzinom",
                   "moved": "2015-07-04", "path": str(old.relative_to(raw))}],
    }))  # fmt: skip
    return raw, build, topic_dir, cal


def test_build_and_validate(world):
    raw, build, topic_dir, cal = world
    counts = tables.build_all(topic_dir, raw, build, cal, END, START, say=lambda m: None)
    assert counts == {"views_language_daily": 10 + 9, "topics": 2, "series": 3,
                      "totals_daily": 20, "views_country_daily": 1, "calendar": 1,
                      "series_left_out_not_articles": 0,
                      "series_left_out_not_language_editions": 0}  # fmt: skip
    series = {(r["qid"], r["project"]): r for r in
              pq.read_table(build / "tables" / "series.parquet").to_pylist()}  # fmt: skip
    en = series[("Q1", "en.wikipedia")]
    assert (en["first_day"], en["rows"], en["total_views"], en["late_start"]) == (
        date(2015, 7, 1),
        10,
        17,
        False,
    )
    de = series[("Q1", "de.wikipedia")]
    assert (de["first_day"], de["rename_check"], de["old_titles"], de["total_views"]) == (
        date(2015, 7, 2),
        "renamed",
        "Mammakarzinom",
        8,
    )
    assert series[("Q2", "en.wikipedia")]["status"] == 404
    assert en["rename_check"] == "not_late"
    totals = pq.read_table(build / "tables" / "totals_daily.parquet").to_pylist()
    auto = {(r["project"], r["date"].day): r["views_automated"] for r in totals}
    assert auto[("en.wikipedia", 2)] is None and auto[("en.wikipedia", 3)] == 30
    assert auto[("de.wikipedia", 5)] is None
    lang = pq.read_table(build / "tables" / "views_language_daily.parquet")
    en_rows = [r for r in lang.to_pylist() if r["project"] == "en.wikipedia"]
    assert [r["views"] for r in en_rows] == [10, 0, 0, 0, 7, 0, 0, 0, 0, 0]
    cty = pq.read_table(build / "tables" / "views_country_daily.parquet").to_pylist()
    assert cty == [{"date": date(2015, 7, 5), "qid": "Q1", "project": "en.wikipedia",
                    "country": "US", "page_id": 1, "views_dp": 120,
                    "release_threshold": 90}]  # fmt: skip
    result = validate.check(build / "tables", END)
    assert result["problems"] == []


def test_validate_finds_problems(world):
    raw, build, topic_dir, cal = world
    tables.build_all(topic_dir, raw, build, cal, END, START, say=lambda m: None)
    path = build / "tables" / "views_country_daily.parquet"
    t = pq.read_table(path)
    bad = pa.table({**{c: t[c] for c in t.column_names},
                    "views_dp": pa.array([50], pa.int64())}, schema=t.schema)  # fmt: skip
    pq.write_table(bad, path)
    lang = build / "tables" / "views_language_daily.parquet"
    lt = pq.read_table(lang)
    pq.write_table(pa.concat_tables([lt, lt.slice(0, 1)]), lang)
    pq.write_table(pa.table({"person": ["x"]}), build / "tables" / "people.parquet")
    problems = validate.check(build / "tables", END)["problems"]
    text = " ".join(problems)
    assert "below the release threshold" in text
    assert "duplicate keys" in text
    assert "people: not a release table" in text
    assert "rows/days/views do not match" in text


def test_validate_reports_missing_tables(tmp_path):
    result = validate.check(tmp_path, END)
    assert "topics: missing" in result["problems"]


def test_row_models_refuse_bad_rows():
    with pytest.raises(ValidationError):
        schema.CountryDay(date=END, qid="Q1", project="en.wikipedia", country="US", page_id=1,
                          views_dp=89, release_threshold=90)  # fmt: skip
    with pytest.raises(ValidationError):
        schema.SeriesRow(qid="Q1", project="en.wikipedia", title="t", core=True, status=200,
                         first_day=START, last_day=END, rows=3, total_views=1,
                         late_start=False, rename_check="not_late")  # fmt: skip
    with pytest.raises(ValidationError):
        schema.SeriesRow(qid="Q1", project="en.wikipedia", title="t", core=True, status=404,
                         first_day=START, last_day=END, rows=10, total_views=1,
                         late_start=False, rename_check="not_late")  # fmt: skip
    with pytest.raises(ValidationError):
        schema.SeriesRow(qid="Q1", project="en.wikipedia", title="t", core=True, status=200,
                         first_day=START, last_day=END, rows=10, total_views=1,
                         late_start=False, rename_check="renamed")  # fmt: skip
    with pytest.raises(ValidationError, match="not 'not_late'"):
        schema.SeriesRow(qid="Q1", project="en.wikipedia", title="t", core=True, status=200,
                         first_day=START, last_day=END, rows=10, total_views=1,
                         late_start=True, rename_check="not_late")  # fmt: skip
    with pytest.raises(ValidationError):
        schema.TotalsDay(date=END, project="en.wikipedia", views=1, views_automated=-1)
    with pytest.raises(ValidationError):
        schema.LanguageDay(date=END, qid="Q1", project="en.wikipedia", views=-1, extra=1)
    with pytest.raises(ValidationError):
        schema.TopicRow(qid="Q1", kind="cancer", wikipedias=9, few_wikipedias=True,
                        selected_by="icd10_c", provenance="rule_selected")  # fmt: skip
    ok = schema.to_model("calendar", {"event_id": "a", "kind": "approval", "name": "abc",
                                      "start": END, "end": None, "country": "US", "body": "b",
                                      "source_url": "https://x", "source_date": None,
                                      "retrieved": END, "topics": "Q1|Q2", "read_from": "",
                                      "provenance": "human_written", "model": ""})  # fmt: skip
    assert ok.topics == ("Q1", "Q2") and ok.read_from is None


def test_titles_that_are_not_articles_are_left_out(world):
    raw, build, topic_dir, cal = world
    (build / "backfill").mkdir(parents=True, exist_ok=True)
    (build / "backfill" / "titles.json").write_text(json.dumps(
        {"titles": {}, "not_articles": [{"qid": "Q2", "project": "en.wikipedia",
                                         "state": "redirect"}]}))  # fmt: skip
    counts = tables.build_all(topic_dir, raw, build, cal, END, START, say=lambda m: None)
    assert counts["series"] == 2 and counts["topics"] == 1
    assert counts["series_left_out_not_articles"] == 1
    topics = pq.read_table(build / "tables" / "topics.parquet").to_pylist()
    assert [(t["qid"], t["wikipedias"]) for t in topics] == [("Q1", 2)]
    assert validate.check(build / "tables", END)["problems"] == []


def test_calendar_keeps_only_links_to_released_topics(world):
    _, _, _, cal = world
    assert tables.calendar_table(cal, {"Q9"}).to_pylist()[0]["topics"] == ""
    assert tables.calendar_table(cal, {"Q1"}).to_pylist()[0]["topics"] == "Q1"


def test_projects_that_are_not_language_editions_are_left_out(world):
    raw, build, topic_dir, cal = world
    with (topic_dir / "series.csv").open("a") as fh:
        fh.write("Q1,abstract.wikipedia,Q1,0\n")
    kept, left = tables.released(
        [{"qid": "Q1", "project": "abstract.wikipedia", "title": "Q1"},
         {"qid": "Q1", "project": "en.wikipedia", "title": "Breast cancer"}], build)  # fmt: skip
    assert [s["project"] for s in kept] == ["en.wikipedia"]
    assert left == {"not_articles": 0, "not_language_editions": 1}
    counts = tables.build_all(topic_dir, raw, build, cal, END, START, say=lambda m: None)
    assert counts["series_left_out_not_language_editions"] == 1 and counts["series"] == 3


@pytest.mark.parametrize(
    ("found", "joins", "late", "want"),
    [
        ("renamed", ["x"], True, "renamed"),
        ("no_redirect", [], True, "no_rename_found"),
        ("no_move_found", [], True, "no_rename_found"),
        ("new_page", [], True, "new_page"),
        (None, [], True, "not_checked"),
        (None, [], False, "not_late"),
        (None, ["x"], False, "renamed"),
    ],
)
def test_rename_check_values(found, joins, late, want):
    assert tables.rename_check(found, joins, late) == want


def test_renames_json_with_outcomes(tmp_path):
    path = tmp_path / "renames.json"
    path.write_text(json.dumps({"checked": [["Q1", "en.wikipedia", "new_page"],
                                            ["Q2", "en.wikipedia"]], "joins": []}))  # fmt: skip
    got = tables.read_renames(path, tmp_path)
    assert got.checked == {
        ("Q1", "en.wikipedia"): "new_page",
        ("Q2", "en.wikipedia"): "no_redirect",
    }


def test_an_old_title_listed_twice_is_added_once(world):
    raw, build, topic_dir, cal = world
    once = tables.build_all(topic_dir, raw, build, cal, END, START, say=lambda m: None)
    lang = pq.read_table(build / "tables" / "views_language_daily.parquet").to_pylist()
    series = pq.read_table(build / "tables" / "series.parquet").to_pylist()
    # the article was moved into its title a second time: the move log, and so the renames
    # file, lists the same old title again with the later date
    path = build / "renames" / "renames.json"
    found = json.loads(path.read_text())
    found["joins"].append({**found["joins"][0], "moved": "2015-07-09"})
    path.write_text(json.dumps(found))
    listed = tables.read_renames(path, raw).joins[("Q1", "de.wikipedia")]
    assert [r.moved for r in listed] == [date(2015, 7, 4), date(2015, 7, 9)]  # the file as it is
    assert [r.moved for r in tables.once_each(listed)] == [date(2015, 7, 4)]
    twice = tables.build_all(topic_dir, raw, build, cal, END, START, say=lambda m: None)
    assert twice == once
    assert pq.read_table(build / "tables" / "views_language_daily.parquet").to_pylist() == lang
    assert pq.read_table(build / "tables" / "series.parquet").to_pylist() == series
    de = next(r for r in series if (r["qid"], r["project"]) == ("Q1", "de.wikipedia"))
    assert (de["total_views"], de["old_titles"], de["rename_check"]) == (
        8,
        "Mammakarzinom",
        "renamed",
    )
    # two different old titles of one series are both added
    other = backfill.old_title_path(raw, START, END, "de.wikipedia", "Q1", "Brustdruesenkrebs")
    backfill.write_gz(other, {"status": 200, "body": {"items": items([(3, 4)])}})
    found["joins"].append({"qid": "Q1", "project": "de.wikipedia", "old_title": "Brustdruesenkrebs",
                           "moved": "2015-07-06", "path": str(other.relative_to(raw))})  # fmt: skip
    path.write_text(json.dumps(found))
    tables.build_all(topic_dir, raw, build, cal, END, START, say=lambda m: None)
    series = pq.read_table(build / "tables" / "series.parquet").to_pylist()
    de = next(r for r in series if (r["qid"], r["project"]) == ("Q1", "de.wikipedia"))
    assert (de["total_views"], de["old_titles"]) == (12, "Brustdruesenkrebs|Mammakarzinom")


def test_steps_on_time(world):
    raw, build, topic_dir, cal = world
    tables.build_all(topic_dir, raw, build, cal, END, START, say=lambda m: None)
    assert tables.steps_on_time(build / "tables") == (0, 2)
    assert tables.steps_on_time(build / "tables", factor=1, least=1) == (0, 2)  # one month only
