"""The command line: the logged ``get`` command and ``log-call``."""

from __future__ import annotations

from cancerpulse import cli
from cancerpulse.client import UsageLog
from tests.conftest import FakeResponse, FakeSession


def run(argv, tmp_path, handler=None):
    said: list[str] = []
    session = FakeSession(handler) if handler else None
    code = cli.main(
        ["--root", str(tmp_path), "--min-interval", "0", *argv], say=said.append, session=session
    )
    return code, said, session


def test_get_saves_the_answer_and_logs_the_call(tmp_path):
    code, said, session = run(
        ["get", "https://example.org/terms?x=1", "--out", "terms.html", "--accept", "text/html"],
        tmp_path,
        lambda m, u, p, h: FakeResponse(200, content=b"<html>ok</html>"),
    )
    assert code == 0
    assert (tmp_path / "data/interim/pages/terms.html").read_bytes() == b"<html>ok</html>"
    rows = UsageLog(tmp_path / "data/usage_log.csv").rows()
    assert [(r["host"], r["path"], r["status"]) for r in rows] == [("example.org", "/terms", "200")]
    assert session.calls[0][3]["Accept"] == "text/html"
    assert "1 calls" in said[-1]


def test_get_reports_an_error_status(tmp_path):
    code, _, _ = run(
        ["get", "https://example.org/gone", "--out", "gone.html"],
        tmp_path,
        lambda m, u, p, h: FakeResponse(404, content=b"no"),
    )
    assert code == 1


def test_get_stops_on_a_block(tmp_path):
    code, said, _ = run(
        ["get", "https://example.org/x", "--out", "x.html"],
        tmp_path,
        lambda m, u, p, h: FakeResponse(403, content=b""),
    )
    assert code == 3
    assert "blocked" in said[-1]


def test_get_stops_at_the_cap(tmp_path):
    log = UsageLog(tmp_path / "data/usage_log.csv")
    for _ in range(8):
        log.append("GET", "https://query.wikidata.org/sparql", 200, 1, "2099-01-01T00:00:00Z")
    argv = ["--since", "2099-01-01T00:00:00Z", "get", "https://query.wikidata.org/sparql"]
    code, said, session = run(
        [*argv, "--out", "q"],
        tmp_path,
        lambda m, u, p, h: FakeResponse(200, content=b"{}"),
    )
    assert code == 4
    assert "wdqs call cap" in said[-1]
    assert session.calls == []


def test_log_call_adds_a_row(tmp_path):
    code, _, _ = run(
        ["log-call", "GET", "https://api.github.com/search/repositories", "200", "1234"], tmp_path
    )
    assert code == 0
    rows = UsageLog(tmp_path / "data/usage_log.csv").rows()
    assert rows[0]["host"] == "api.github.com"
    assert rows[0]["bytes"] == "1234"


def test_default_since(monkeypatch):
    monkeypatch.setenv(cli.ENV_SINCE, "2026-12-04T00:00:00Z")
    assert cli.default_since() == "2026-12-04T00:00:00Z"
    monkeypatch.delenv(cli.ENV_SINCE)
    assert cli.default_since().endswith("T00:00:00Z")


def test_get_list_fetches_each_once_and_skips_saved_names(tmp_path):
    lst = tmp_path / "list.tsv"
    lst.write_text(
        "# terms\nok.html\thttps://example.org/a\n\ngone.html\thttps://example.org/b\n"
        "blocked.html\thttps://blocked.org/c\n",
        encoding="utf-8",
    )

    def handler(m, u, p, h):
        if "blocked" in u:
            return FakeResponse(403, content=b"")
        return FakeResponse(200 if u.endswith("/a") else 404, content=b"x")

    code, said, session = run(["get-list", str(lst)], tmp_path, handler)
    assert code == 1
    assert (tmp_path / "data/interim/pages/ok.html").exists()
    assert any("stopped" in s for s in said)
    assert len(session.calls) == 3
    code, _, session = run(["get-list", str(lst)], tmp_path, handler)
    assert len(session.calls) == 1  # only the blocked one is tried again in a new run


def test_wdqs_probe_reports_the_rows(tmp_path):
    body = {
        "results": {
            "bindings": [
                {"item": {"type": "uri", "value": "http://www.wikidata.org/entity/Q128581"}}
            ]
        }
    }
    code, said, session = run(["wdqs-probe"], tmp_path, lambda m, u, p, h: FakeResponse(200, body))
    assert code == 0
    assert "1 rows (Q128581)" in said[-1]
    assert session.calls[0][1] == "https://query.wikidata.org/sparql"


def test_pilot_needs_the_drive(tmp_path):
    import pytest

    with pytest.raises(SystemExit, match="drive"):
        run(["pilot", "summary"], tmp_path)


def test_pilot_steps_through_the_command_line(tmp_path, monkeypatch):
    import json

    from cancerpulse import pilot
    from tests.test_pilot import handler

    monkeypatch.setattr(pilot, "TITLES", ("Breast cancer", "Chemotherapy"))
    monkeypatch.setattr(pilot, "PROJECTS", ("en.wikipedia",))
    monkeypatch.setattr(pilot, "LATE_START_DAYS", 3)
    (tmp_path / "data/raw").mkdir(parents=True)
    (tmp_path / "data/topics").mkdir(parents=True)
    (tmp_path / "data/topics/topics.csv").write_text(
        "qid,kind,en_title\nQ1,cancer,Breast cancer\nQ2,treatment,Chemotherapy\n", encoding="utf-8"
    )
    (tmp_path / "data/interim/topics").mkdir(parents=True)
    (tmp_path / "data/interim/topics/titles.csv").write_text(
        "qid,project,title\nQ1,en.wikipedia,Breast cancer\nQ2,en.wikipedia,Chemotherapy\n",
        encoding="utf-8",
    )
    common = [
        "--topics", str(tmp_path / "data/topics/topics.csv"),
        "--titles", str(tmp_path / "data/interim/topics/titles.csv"),
        "--end", "2015-07-10", "--days", "2031-01-01",
    ]  # fmt: skip
    for step in ("views", "redirects", "redirect-views", "moves"):
        code, said, _ = run(
            ["pilot", step, *common, "--sample", "Breast cancer"], tmp_path, handler
        )
        assert code == 0, said
    code, said, _ = run(
        ["pilot", "dp", *common],
        tmp_path,
        lambda m, u, p, h: FakeResponse(200, headers={"Content-Length": "0"}),  # an empty file
    )
    assert code == 0 and said[0] == "dp: 0 fetched"
    code, said, _ = run(["pilot", "summary", *common], tmp_path)
    out = json.loads((tmp_path / "data/interim/pilot/summary.json").read_text())
    assert out["pairs_fetched"] == 2 and out["late_series_with_a_move_into_the_title"] == 1


def test_calendar_sample_writes_the_file(tmp_path, monkeypatch):
    from datetime import date

    from cancerpulse import events
    from cancerpulse.models import CalendarEvent

    one = CalendarEvent(
        event_id="guideline-2021-03-09-x", kind="guideline", name="Lung Cancer: Screening",
        start=date(2021, 3, 9), body="USPSTF", source_url="https://example.org/x",
        retrieved=date(2026, 12, 4), provenance="human_written",
    )  # fmt: skip
    monkeypatch.setattr(events, "sample_events", lambda pages, retrieved: [one])
    code, said, _ = run(["calendar-sample"], tmp_path)
    assert code == 0 and "1 events" in said[0]
    assert events.read_events(tmp_path / "data/calendar/sample.csv") == [one]
