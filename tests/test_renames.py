from __future__ import annotations

import json
from datetime import date

from cancerpulse import backfill, renames
from tests.conftest import FakeResponse

START, END = date(2015, 7, 1), date(2026, 12, 3)
LATE = [
    {"qid": "Q1", "project": "de.wikipedia", "title": "Neu", "first_day": "2020-01-10", "views": 5},
    {
        "qid": "Q2",
        "project": "de.wikipedia",
        "title": "Umbenannt",
        "first_day": "2019-03-01",
        "views": 50,
    },
    {
        "qid": "Q3",
        "project": "de.wikipedia",
        "title": "Ohne",
        "first_day": "2018-01-01",
        "views": 9,
    },
    {
        "qid": "Q4",
        "project": "xx.wikipedia",
        "title": "Klein",
        "first_day": "2018-01-01",
        "views": 1,
    },
]


def handler(method, url, params, headers):
    if "per-article" in url:
        return FakeResponse(200, {"items": []})
    if params.get("prop") == "redirects":
        pages = [
            {"title": "Neu", "redirects": [{"title": "Neu2"}]},
            {"title": "Umbenannt", "redirects": [{"title": "Alt"}, {"title": "Andere"}]},
            {"title": "Ohne"},
            {"title": "Klein", "redirects": [{"title": "K"}]},
        ]
        return FakeResponse(200, {"query": {"pages": pages}})
    if params.get("prop") == "revisions":
        ts = {
            "Neu": "2020-01-09T10:00:00Z",
            "Umbenannt": "2009-05-01T00:00:00Z",
            "Klein": "2010-01-01T00:00:00Z",
        }[params["titles"]]
        return FakeResponse(200, {"query": {"pages": [{"revisions": [{"timestamp": ts}]}]}})
    if params.get("list") == "logevents":
        if params["letitle"] == "Alt":
            ev = [
                {
                    "title": "Alt",
                    "timestamp": "2019-03-01T08:00:00Z",
                    "logpage": 7,
                    "params": {"target_title": "Umbenannt", "target_ns": 0},
                }
            ]
        else:
            ev = []
        return FakeResponse(200, {"query": {"logevents": ev}})
    raise AssertionError(params)


def test_check_finds_new_pages_renames_and_respects_the_cap(make_client, tmp_path):
    client, session = make_client(handler)
    core = {"de.wikipedia"}
    out = renames.check(client, tmp_path, LATE, core, cap=6, day=date(2026, 12, 4),
                        say=lambda m: None)  # fmt: skip
    by = {r["qid"]: r for r in out["results"]}
    assert by["Q2"]["outcome"] == "renamed"
    assert by["Q2"]["old_titles"] == [{"title": "Alt", "moved": "2019-03-01"}]
    assert by["Q1"]["outcome"] == "new_page"
    assert by["Q3"]["outcome"] == "no_redirect"
    # Q4 (not core, fewest views) is last: its creation and move calls would pass the cap
    assert "Q4" not in by and out["stopped"] == "cap"
    assert out["calls"] == 6  # including xx.wikipedia's redirects batch
    asked = [c[2] for c in session.calls]
    assert not any(
        "user" in str(p.get("rvprop", "")) or "user" in str(p.get("leprop", "")) for p in asked
    )
    joins = renames.fetch_old_views(
        client, tmp_path, out["results"], START, END, say=lambda m: None
    )
    assert joins[0]["old_title"] == "Alt" and joins[0]["path"].endswith(".json.gz")
    assert "old-" in joins[0]["path"]
    renames.write_renames(tmp_path, out, joins)
    saved = json.loads((tmp_path / "renames" / "renames.json").read_text())
    assert ["Q2", "de.wikipedia", "renamed"] in saved["checked"]
    summary = json.loads((tmp_path / "renames" / "summary.json").read_text())
    assert summary["renamed"] == 1 and summary["old_titles_joined"] == 1
    # A second run reads what was written and sends nothing for those series.
    n = len(session.calls)
    again = renames.check(client, tmp_path, LATE[:3], core, cap=6, day=date(2026, 12, 4),
                          say=lambda m: None)  # fmt: skip
    assert len(session.calls) == n and again["checked"] == 3
    assert backfill.read_gz(tmp_path / "renames" / "2026-12-04" / "de.wikipedia" / "Q2.json.gz")


def test_order_puts_core_and_most_read_first():
    got = [r["qid"] for r in renames.order(LATE, {"de.wikipedia"})]
    assert got == ["Q2", "Q3", "Q1", "Q4"]


def test_a_later_day_reuses_findings_and_asks_only_unchecked_titles(make_client, tmp_path):
    client, session = make_client(handler)
    core = {"de.wikipedia"}
    renames.check(client, tmp_path, LATE[1:2], core, cap=10, day=date(2026, 12, 4),
                  say=lambda m: None)  # fmt: skip
    n = len(session.calls)
    out = renames.check(client, tmp_path, LATE[:3], core, cap=10, day=date(2026, 12, 6),
                        say=lambda m: None)  # fmt: skip
    assert out["checked"] == 3
    batches = [c[2]["titles"] for c in session.calls[n:] if c[2].get("prop") == "redirects"]
    assert batches and all("Umbenannt" not in b for b in batches)
    assert not (tmp_path / "renames" / "2026-12-06" / "de.wikipedia" / "Q2.json.gz").exists()
    assert (tmp_path / "renames" / "2026-12-06" / "de.wikipedia" / "Q1.json.gz").exists()


def test_an_old_title_is_fetched_once_and_a_span_without_views_is_stored_as_404(
    make_client, tmp_path
):
    def answers(method, url, params, headers):
        return FakeResponse(404, {"detail": "no data"}) if "/Quiet/" in url else handler(
            method, url, params, headers)  # fmt: skip

    client, session = make_client(answers)
    week = (date(2026, 12, 4), date(2026, 12, 14))
    assert renames.fetch_old_title(client, tmp_path, "de.wikipedia", "Q2", "Alt", *week) == "200"
    assert renames.fetch_old_title(client, tmp_path, "de.wikipedia", "Q2", "Alt", *week) == "exists"
    assert renames.fetch_old_title(client, tmp_path, "de.wikipedia", "Q2", "Quiet", *week) == "404"
    assert len(session.calls) == 2
    quiet = backfill.read_gz(
        backfill.old_title_path(tmp_path, *week, "de.wikipedia", "Q2", "Quiet")
    )
    assert (quiet["status"], quiet["body"], quiet["start"], quiet["end"]) == (
        404, None, "2026-12-04", "2026-12-14")  # fmt: skip
