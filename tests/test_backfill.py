from __future__ import annotations

import json
import shutil
from datetime import date

import pytest
import requests

from cancerpulse import backfill, durable
from cancerpulse.client import CallCapReached
from tests.conftest import FakeResponse, during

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


# --- the store goes away during a run --------------------------------------------------------

GONE = "StoreGone: the store cannot be written: the drive may have gone away."


def many(n):
    return [backfill.Series(f"Q{i}", "en.wikipedia", f"T{i}") for i in range(1, n + 1)]


def views_run(client, raw, series, progress_path, said=None, pause=lambda: None):
    return backfill.run_views(client, raw, series, START, END, progress_path, pause=pause,
                              say=said.append if said is not None else lambda m: None)  # fmt: skip


def test_run_views_stops_when_the_drive_goes_during_a_call(make_client, drive):
    path = drive.build / "update" / "progress.json"
    client, session = make_client(drive.during(4, handler_for({})))
    said: list[str] = []
    progress = views_run(client, drive.raw, many(10), path, said)
    assert len(session.calls) == 4  # the call under way, and none after it
    assert progress.stopped == GONE and progress.done == 3
    assert progress.failures == [{"qid": "Q4", "project": "en.wikipedia",
                                  "error": GONE.removeprefix("StoreGone: ")}]  # fmt: skip
    assert said == [
        "stopped at 3 of 10: the store cannot be written: the drive may have gone away."
    ]
    assert not drive.folder.exists()  # nothing was made in its place
    # the drive is back: only the seven series left are asked
    drive.plug_in()
    client, session = make_client(handler_for({}))
    progress = views_run(client, drive.raw, many(10), path)
    assert len(session.calls) == 7 and dict(progress.statuses) == {"200": 7, "exists": 3}
    assert progress.stopped == "" and json.loads(path.read_text())["stopped"] == ""


def test_run_views_makes_no_call_when_the_drive_goes_between_two_calls(make_client, drive):
    client, session = make_client(handler_for({}))
    progress = views_run(client, drive.raw, many(10), drive.build / "update" / "progress.json",
                         pause=lambda: drive.unplug() if len(session.calls) == 3 else None)  # fmt: skip
    assert len(session.calls) == 3 and progress.done == 3 and progress.stopped == GONE


def test_run_views_makes_no_call_when_the_drive_is_gone_at_the_start(make_client, drive):
    drive.unplug()
    client, session = make_client(handler_for({}))
    said: list[str] = []
    progress = views_run(client, drive.raw, many(3), drive.build / "update" / "p.json", said)
    assert session.calls == [] and progress.stopped == GONE
    assert said[0].startswith("stopped at 0 of 3: the store cannot be written")


@pytest.mark.parametrize("remove", [False, True], ids=["renamed", "removed"])
def test_run_views_never_begins_a_store_again_that_was_moved_away(make_client, tmp_path, remove):
    """A plain folder in place of a link: writing an answer would make the folder again."""
    raw = tmp_path / "raw"
    path = tmp_path / "progress" / "p.json"

    def go():
        raw.rename(tmp_path / "elsewhere") if not remove else shutil.rmtree(raw)

    client, session = make_client(during(3, go, handler_for({})))
    progress = views_run(client, raw, many(10), path)
    assert len(session.calls) == 3 and progress.stopped == GONE and not raw.exists()
    # the progress file's folder is still there, so the stop is in the file too
    saved = json.loads(path.read_text())
    assert (saved["stopped"], saved["done"], saved["left"]) == (GONE, 2, 8)


def test_run_views_stops_when_only_the_progress_files_folder_goes(make_client, tmp_path):
    raw, folder = tmp_path / "raw", tmp_path / "progress"
    client, session = make_client(
        during(3, lambda: folder.rename(tmp_path / "elsewhere"), handler_for({}))
    )
    progress = views_run(client, raw, many(10), folder / "p.json")
    # the third answer was stored; the check before the fourth call ends the run
    assert len(session.calls) == 3 and progress.done == 3 and progress.stopped == GONE
    assert not folder.exists()


@pytest.mark.parametrize(("n", "left"), [(40, 15), (25, 0)], ids=["periodic", "last"])
def test_run_views_stops_when_the_drive_goes_before_progress_is_saved(
    make_client, drive, monkeypatch, n, left
):
    save = backfill.Progress.save

    def late(self):
        drive.unplug()
        save(self)

    monkeypatch.setattr(backfill.Progress, "save", late)
    client, session = make_client(handler_for({}))
    progress = views_run(client, drive.raw, many(n), drive.build / "update" / "progress.json")
    assert len(session.calls) == 25 and progress.done == 25 and progress.stopped == GONE
    assert progress.planned - progress.done == left and len(progress.failures) == (left > 0)


def test_an_error_while_saving_progress_with_the_store_there_is_not_hidden(
    make_client, drive, monkeypatch
):
    def full(self):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(backfill.Progress, "save", full)
    client, _ = make_client(handler_for({}))
    with pytest.raises(OSError, match="No space left"):
        views_run(client, drive.raw, many(3), drive.build / "update" / "progress.json")


def cut(*request):
    """An answer cut short: an ``OSError`` that says nothing about the store."""
    raise requests.exceptions.ChunkedEncodingError("cut short")


@pytest.mark.parametrize("bad", [cut, lambda *r: FakeResponse(400, {"x": 1})], ids=["cut", "400"])
def test_an_error_of_one_call_with_the_store_there_does_not_stop_the_run(make_client, drive, bad):
    assert issubclass(requests.exceptions.ChunkedEncodingError, OSError)
    good = handler_for({})
    client, session = make_client(lambda *r: bad(*r) if "/T2/" in r[1] else good(*r))
    progress = views_run(client, drive.raw, many(5), drive.build / "update" / "progress.json")
    assert len(session.calls) == 5 and progress.done == 4 and progress.stopped == ""
    assert [f["qid"] for f in progress.failures] == ["Q2"]


def test_run_views_stops_in_its_own_words_when_the_network_and_the_drive_go(make_client, drive):
    """One hub can carry both: the refusal is recorded, and its progress cannot be saved."""

    def off(*request):
        raise requests.ConnectionError("no route")

    client, _ = make_client(drive.during(1, off), max_retries=1)
    progress = views_run(client, drive.raw, many(5), drive.build / "update" / "progress.json")
    assert progress.stopped == "SourceBlocked: wikimedia.org kept failing (network) after retries."


def totals_run(client, raw, pause=lambda: None):
    projects = ["de.wikipedia", "en.wikipedia", "fr.wikipedia"]
    return backfill.run_totals(client, raw, projects, START, END, pause=pause, say=lambda m: None)


def test_run_totals_stops_when_the_drive_goes_during_a_call(make_client, drive):
    client, session = make_client(drive.during(2, handler_for({})))
    with pytest.raises(durable.StoreGone):
        totals_run(client, drive.raw)
    assert len(session.calls) == 2
    drive.plug_in()
    client, session = make_client(handler_for({}))
    assert totals_run(client, drive.raw) == {"exists": 1, "200": 2} and len(session.calls) == 2


def test_run_totals_makes_no_call_when_the_drive_goes_between_two_calls(make_client, drive):
    client, session = make_client(handler_for({}))
    with pytest.raises(durable.StoreGone):
        totals_run(client, drive.raw, lambda: drive.unplug() if len(session.calls) == 1 else None)
    assert len(session.calls) == 1


def test_run_totals_stops_when_the_drive_goes_while_an_answer_is_written(
    make_client, drive, monkeypatch
):
    def publish(*args, **kwargs):
        drive.unplug()
        raise OSError(6, "Device not configured")

    monkeypatch.setattr(durable, "publish", publish)
    client, session = make_client(handler_for({}))
    with pytest.raises(durable.StoreGone):
        totals_run(client, drive.raw)
    assert len(session.calls) == 1


def test_a_total_that_fails_with_the_store_there_is_still_an_error(make_client, drive):
    client, _ = make_client(handler_for({"/en.wikipedia/": FakeResponse(400, {"x": 1})}))
    with pytest.raises(requests.HTTPError):
        totals_run(client, drive.raw)
