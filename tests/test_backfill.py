from __future__ import annotations

import json
from datetime import date

import pytest

from cancerpulse import backfill
from cancerpulse.client import CallCapReached
from tests.conftest import FakeResponse

START, END = date(2015, 7, 1), date(2015, 7, 10)


def items(days, views=5, agent="user"):
    return [
        {"project": "en.wikipedia", "article": "X", "granularity": "daily",
         "timestamp": f"201507{d:02d}00", "access": "all-access", "agent": agent, "views": views}
        for d in days
    ]  # fmt: skip


def handler_for(answers):
    def handler(method, url, params, headers):
        for key, resp in answers.items():
            if key in url:
                return resp
        return FakeResponse(200, {"items": items(range(1, 11))})

    return handler


def test_paths_carry_ids_not_titles(tmp_path):
    p = backfill.views_path(tmp_path, START, END, "en.wikipedia", "Q1")
    assert p.relative_to(tmp_path).as_posix() == (
        "views/2015-07-01_2015-07-10/en.wikipedia/Q1.json.gz"
    )
    t = backfill.totals_path(tmp_path, START, END, "de.wikipedia")
    assert t.name == "de.wikipedia.json.gz" and t.parent.name == "user"


def test_aggregate_url():
    assert backfill.aggregate_url("en.wikipedia", START, END) == (
        "https://wikimedia.org/api/rest_v1/metrics/pageviews/aggregate/en.wikipedia/"
        "all-access/user/daily/2015070100/2015071000"
    )


def test_run_views_fetches_once_and_resumes(make_client, tmp_path):
    client, session = make_client(handler_for({"/Gone/": FakeResponse(404, {"type": "not found"})}))
    series = [
        backfill.Series("Q1", "en.wikipedia", "Breast cancer"),
        backfill.Series("Q2", "de.wikipedia", "Gone"),
    ]
    progress = backfill.run_views(
        client, tmp_path, series, START, END, tmp_path / "p.json", pause=lambda: None,
        say=lambda m: None,
    )  # fmt: skip
    assert (progress.done, progress.fetched, progress.calls) == (2, 2, 2)
    assert dict(progress.statuses) == {"200": 1, "404": 1}
    path = backfill.views_path(tmp_path, START, END, "en.wikipedia", "Q1")
    rec = backfill.read_gz(path)
    assert rec["title"] == "Breast cancer" and rec["qid"] == "Q1" and rec["status"] == 200
    assert oct(path.stat().st_mode & 0o777) == "0o444"
    saved = json.loads((tmp_path / "p.json").read_text())
    assert saved["left"] == 0 and saved["fetched_this_run"] == 2
    again = backfill.run_views(
        client, tmp_path, series, START, END, tmp_path / "p.json", pause=lambda: None,
        say=lambda m: None,
    )  # fmt: skip
    assert again.fetched == 0 and dict(again.statuses) == {"exists": 2}
    assert len(session.calls) == 2


def test_run_views_reuses_the_pilot(make_client, tmp_path):
    client, session = make_client(handler_for({}))
    pilot = tmp_path / "pilot"
    f = pilot / "pageviews" / "en.wikipedia" / "Q1.json"
    f.parent.mkdir(parents=True)
    f.write_text(json.dumps({"project": "en.wikipedia", "title": "A", "start": "2015-07-01",
                             "end": "2015-07-10", "status": 200, "retrieved": "x",
                             "body": {"items": items([1, 2])}}))  # fmt: skip
    series = [
        backfill.Series("Q1", "en.wikipedia", "A"),
        backfill.Series("Q2", "en.wikipedia", "B"),
    ]
    progress = backfill.run_views(client, tmp_path, series, START, END, tmp_path / "p.json",
                                  pilot_root=pilot, pause=lambda: None, say=lambda m: None)  # fmt: skip
    assert (progress.reused, progress.fetched) == (1, 1)
    assert len(session.calls) == 1
    rec = backfill.read_gz(backfill.views_path(tmp_path, START, END, "en.wikipedia", "Q1"))
    assert rec["copied_from"] == "pilot"
    # A pilot file for another title is not reused.
    assert (
        backfill.pilot_record(pilot, backfill.Series("Q1", "en.wikipedia", "Z"), START, END) is None
    )


def test_run_views_stops_cleanly_at_a_cap(make_client, tmp_path):
    from cancerpulse.client import Budget

    client, _ = make_client(handler_for({}), budget=Budget(caps={"analytics": 1}))
    series = [backfill.Series(f"Q{i}", "en.wikipedia", f"T{i}") for i in range(1, 4)]
    said = []
    progress = backfill.run_views(client, tmp_path, series, START, END, tmp_path / "p.json",
                                  pause=lambda: None, say=said.append)  # fmt: skip
    assert progress.done == 1
    assert "CallCapReached" in progress.stopped
    assert json.loads((tmp_path / "p.json").read_text())["left"] == 2
    assert isinstance(CallCapReached("x"), RuntimeError)


def test_one_bad_answer_does_not_stop_the_run(make_client, tmp_path):
    client, _ = make_client(handler_for({"/Bad/": FakeResponse(400, {"x": 1})}))
    series = [
        backfill.Series("Q1", "en.wikipedia", "Bad"),
        backfill.Series("Q2", "en.wikipedia", "Ok"),
    ]
    progress = backfill.run_views(client, tmp_path, series, START, END, tmp_path / "p.json",
                                  pause=lambda: None, say=lambda m: None)  # fmt: skip
    assert progress.done == 1 and len(progress.failures) == 1


def test_run_totals_and_check(make_client, tmp_path):
    client, session = make_client(handler_for({}))
    out = backfill.run_totals(client, tmp_path, ["en.wikipedia", "de.wikipedia"], START, END,
                              pause=lambda: None, say=lambda m: None)  # fmt: skip
    assert out == {"200": 2}
    assert "aggregate/en.wikipedia/all-access/user/daily" in session.calls[0][1]
    again = backfill.run_totals(client, tmp_path, ["en.wikipedia"], START, END,
                                pause=lambda: None, say=lambda m: None)  # fmt: skip
    assert again == {"exists": 1}
    check = backfill.check_totals(tmp_path, ["en.wikipedia", "fr.wikipedia"], START, END)
    assert check["outcomes"] == {"status_200": 1, "missing": 1}
    assert check["not_ending_on_end"] == []


@pytest.mark.parametrize(
    ("record", "problems"),
    [
        ({"status": 200, "body": {"items": items([1, 2])}}, []),
        ({"status": 200, "body": {"items": items([1, 1])}}, ["duplicate day"]),
        ({"status": 200, "body": {"items": items([11])}}, ["outside the span"]),
        ({"status": 200, "body": {"items": items([1], agent="spider")}}, ["agent"]),
        ({"status": 200, "body": {"items": items([1], views=-1)}}, ["views"]),
        ({"status": 500, "body": None}, ["status 500"]),
        ({"status": 404, "body": None}, []),
    ],
)
def test_check_record(record, problems):
    assert backfill.check_record(record, START, END) == problems


def test_check_views_counts_late_starts_and_missing(tmp_path):
    def put(qid, days, status=200):
        backfill.write_gz(
            backfill.views_path(tmp_path, START, END, "en.wikipedia", qid),
            {"title": qid, "status": status, "body": {"items": items(days)} if days else None},
        )

    put("Q1", range(1, 11))
    put("Q2", [10])
    put("Q3", None, 404)
    series = [backfill.Series(q, "en.wikipedia", q) for q in ("Q1", "Q2", "Q3", "Q4")]
    import cancerpulse.backfill as b

    old = b.LATE_START_DAYS
    b.LATE_START_DAYS = 3
    try:
        out = backfill.check_views(tmp_path, series, START, END)
    finally:
        b.LATE_START_DAYS = old
    assert out["outcomes"] == {"missing": 1, "status_200": 2, "status_404": 1}
    assert out["late_starts"] == 1 and out["late"][0]["qid"] == "Q2"
    assert out["last_day"] == {"ends_on_end_day": 2}
    assert out["titles_differ"] == 0


def test_read_record_reads_plain_and_gzip(tmp_path):
    plain = tmp_path / "a.json"
    plain.write_text('{"a": 1}')
    gz = tmp_path / "b.json.gz"
    backfill.write_gz(gz, {"b": 2})
    assert backfill.read_record(plain) == {"a": 1}
    assert backfill.read_record(gz) == {"b": 2}
    assert backfill.series_values({"body": {"items": items([3])}}) == {date(2015, 7, 3): 5}


def test_check_titles_flags_redirects_and_missing(make_client, tmp_path):
    def handler(method, url, params, headers):
        pages = [{"title": "A", "pageid": 1}, {"title": "B", "pageid": 2, "redirect": True},
                 {"title": "C", "missing": True}]  # fmt: skip
        return FakeResponse(200, {"query": {"normalized": [{"from": "a", "to": "A"}],
                                            "pages": pages}})  # fmt: skip

    client, session = make_client(handler)
    series = [backfill.Series("Q1", "en.wikipedia", "a"), backfill.Series("Q2", "en.wikipedia", "B"),
              backfill.Series("Q3", "en.wikipedia", "C")]  # fmt: skip
    out = backfill.check_titles(client, tmp_path, series, date(2026, 12, 4), say=lambda m: None)
    assert out["titles"] == {"article": 1, "redirect": 1, "missing": 1}
    assert [o["qid"] for o in out["not_articles"]] == ["Q2", "Q3"]
    again = backfill.check_titles(client, tmp_path, series, date(2026, 12, 4), say=lambda m: None)
    assert again == out and len(session.calls) == 1


def test_title_batches_keep_addresses_short():
    long = ["அ" * 40 + str(i) for i in range(60)]  # about 360 encoded characters each
    batches = backfill.title_batches(long)
    assert sum(len(b) for b in batches) == 60
    assert all(sum(len(t.encode()) * 3 for t in b) <= 4000 * 1.1 for b in batches)
    assert backfill.title_batches([f"T{i}" for i in range(120)])[0] == [f"T{i}" for i in range(50)]
