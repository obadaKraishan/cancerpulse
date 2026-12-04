"""The pilot on invented answers and a temporary raw folder. No network."""

from __future__ import annotations

import csv
import json
from datetime import date

import pytest

from cancerpulse import pilot
from tests.conftest import FakeResponse

END = date(2015, 7, 10)


@pytest.fixture
def small(monkeypatch, tmp_path):
    """Two topics in two Wikipedias; one pair without an article."""
    monkeypatch.setattr(pilot, "TITLES", ("Breast cancer", "Chemotherapy"))
    monkeypatch.setattr(pilot, "PROJECTS", ("en.wikipedia", "de.wikipedia"))
    monkeypatch.setattr(pilot, "LATE_START_DAYS", 3)
    topics = tmp_path / "topics.csv"
    with topics.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["qid", "kind", "en_title"])
        w.writeheader()
        w.writerow({"qid": "Q1", "kind": "cancer", "en_title": "Breast cancer"})
        w.writerow({"qid": "Q2", "kind": "treatment", "en_title": "Chemotherapy"})
        w.writerow({"qid": "Q3", "kind": "drug", "en_title": "Other"})
    titles = tmp_path / "titles.csv"
    titles.write_text(
        "qid,project,title\nQ1,en.wikipedia,Breast cancer\nQ1,de.wikipedia,Brustkrebs\n"
        "Q2,en.wikipedia,Chemotherapy\nQ2,fr.wikipedia,Chimiothérapie\n",
        encoding="utf-8",
    )
    return pilot.plan(topics, titles), tmp_path / "raw"


def items(days_views):
    return {"items": [{"timestamp": f"{d:%Y%m%d}00", "views": v} for d, v in days_views]}


def handler(m, u, p, h):
    if "/per-article/" in u:
        if "Chemotherapy" in u:  # starts late: first views on 2015-07-08
            return FakeResponse(200, items([(date(2015, 7, 8), 5)]))
        if "Brustkrebs" in u:
            return FakeResponse(404, {})
        if "Breast_carcinoma" in u:
            return FakeResponse(200, items([(date(2015, 7, 1), 10)]))
        return FakeResponse(200, items([(date(2015, 7, 1), 90), (date(2015, 7, 3), 30)]))
    if p.get("prop") == "redirects":
        titles = p["titles"].split("|")
        pages = [{"title": t, "redirects": [{"title": f"{t} (old)"}]} for t in titles]
        if "Breast cancer" in titles:
            pages[titles.index("Breast cancer")]["redirects"].append({"title": "Breast carcinoma"})
        return FakeResponse(200, {"query": {"pages": pages}})
    if p.get("list") == "logevents":
        return FakeResponse(200, {"query": {"logevents": [
            {"logpage": 2, "title": p["letitle"], "timestamp": "2015-07-07T00:00:00Z",
             "params": {"target_title": "Chemotherapy", "target_ns": 0}}]}})  # fmt: skip
    raise AssertionError(u)


def test_plan_lists_every_pair_and_refuses_unknown_titles(small, tmp_path, monkeypatch):
    rows, _ = small
    assert [(r["qid"], r["project"], r["title"]) for r in rows] == [
        ("Q1", "en.wikipedia", "Breast cancer"),
        ("Q1", "de.wikipedia", "Brustkrebs"),
        ("Q2", "en.wikipedia", "Chemotherapy"),
        ("Q2", "de.wikipedia", None),
    ]
    monkeypatch.setattr(pilot, "TITLES", ("Nothing",))
    with pytest.raises(ValueError, match="Nothing"):
        pilot.plan(tmp_path / "topics.csv", tmp_path / "titles.csv")


def test_pilot_steps_and_summary(small, make_client):
    rows, raw = small
    client, _ = make_client(handler)
    assert pilot.fetch_views(client, rows, END, raw, "t") == 3
    assert pilot.fetch_views(client, rows, END, raw, "t") == 0  # written once, never again
    path = pilot.views_path(raw, "en.wikipedia", "Q1")
    assert not (path.stat().st_mode & 0o222)
    values = pilot.series(path, END)
    assert values[date(2015, 7, 2)] == 0 and values[date(2015, 7, 3)] == 30 and len(values) == 10
    assert pilot.series(pilot.views_path(raw, "de.wikipedia", "Q1"), END) is None

    assert pilot.fetch_redirects(client, rows, raw, "t") == 2
    assert pilot.load_redirects(raw)["en.wikipedia"]["Breast cancer"] == [
        "Breast cancer (old)",
        "Breast carcinoma",
    ]
    n = pilot.fetch_redirect_views(client, rows, raw, END, "t", ("Breast cancer",), cap=1)
    assert n == 1
    n = pilot.fetch_redirect_views(client, rows, raw, END, "t", ("Breast cancer",), cap=5)
    assert n == 1  # the other one; the first was saved

    late = pilot.late_starts(rows, raw, END)
    assert [(r["qid"], r["first_day"]) for r in late] == [("Q2", "2015-07-08")]
    assert pilot.check_moves(client, late, raw, "t", cap=0) == 0
    assert pilot.check_moves(client, late, raw, "t", cap=5) == 1

    out = pilot.summary(rows, raw, END, [date(2031, 1, 1)])
    assert out["pairs_planned"] == 4 and out["pairs_with_article"] == 3
    assert out["pairs_fetched"] == 3 and out["pairs_404"] == 1
    assert out["series_starting_late"] == 1
    assert out["late_series_with_a_move_into_the_title"] == 1
    assert out["redirects"]["total"] == 4
    sample = out["redirect_view_sample"]
    # main 90 + 30; redirects 10 (Breast carcinoma) and 120 (the "(old)" title answers as the main)
    assert sample == [{"redirects_fetched": 2, "share_via_redirects": round(130 / 250, 4)}]
    assert out["dp"] == [{"day": "2031-01-01", "file": False}]
    json.dumps(out)


def test_dp_summary_counts_missing_cells(small, tmp_path):
    rows, raw = small
    folder = raw / "dp" / "country_project_page"
    folder.mkdir(parents=True)
    lines = [
        "Germany\tDE\ten.wikipedia\t1\tBreast_cancer\tQ1\t120",
        "Germany\tDE\tde.wikipedia\t5\tBrustkrebs\tQ1\t900",
        "France\tFR\ten.wikipedia\t1\tBreast_cancer\tQ1\t95",
        "France\tFR\tfr.wikipedia\t9\tChimiothérapie\tQ2\t300",
        "Japan\tJP\ten.wikipedia\t7\tOther\tQ99\t500",
    ]
    (folder / "2031-01-02.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    out = pilot.dp_summary(rows, raw, [date(2031, 1, 2)])[0]
    assert out["countries_published"] == 3
    assert out["pilot_pairs"] == 3 and out["pair_country_cells"] == 9
    assert out["rows_found"] == 3 and out["share_of_cells_missing"] == round(1 - 3 / 9, 4)
    assert out["pairs_with_any_country_row"] == 2
    assert out["pairs_with_any_country_row_by_kind"] == {"cancer": 2}
    assert out["rows_for_pilot_items_in_other_wikis"] == 1
    assert out["median_countries_per_pair"] == 1


def test_safe_name():
    assert pilot.safe_name("Cancer/immunotherapy: a b") == "Cancer_immunotherapy_a_b"


def test_redirect_views_path_never_mixes_two_titles(tmp_path):
    folder = tmp_path / "Q1"
    first = pilot.redirect_views_path(folder, "Bronchogenic Carcinoma")
    assert first.name == "Bronchogenic_Carcinoma.json"
    pilot.write_raw(first, {"title": "Bronchogenic Carcinoma"})
    assert pilot.redirect_views_path(folder, "Bronchogenic Carcinoma") == first
    # a file system that ignores case sees the same name for the other title
    other = pilot.redirect_views_path(folder, "Bronchogenic_Carcinoma")
    assert other != first and other.name.startswith("Bronchogenic_Carcinoma_")
