from __future__ import annotations

import json
from datetime import date

import pyarrow.lib
import pytest

from cancerpulse import cli, country, durable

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


# --- a folder goes away during the extract ----------------------------------------------------

FIRST, LAST = date(2026, 11, 1), date(2026, 11, 4)


def a_store(tmp_path):
    """Four daily files (none for the third day) extracted once, and then a larger topic set."""
    source, out = tmp_path / "source", tmp_path / "out"
    source.mkdir()
    for day in (1, 2, 4):
        (source / f"2026-11-0{day}.tsv").write_text(ROWS7)
    country.extract([source], {"Q128581"}, FIRST, LAST, out, lambda m: None)
    return source, out


def contents(folder):
    return {p.name: p.read_bytes() for p in sorted(folder.iterdir())}


def going(monkeypatch, name, happens, at=2):
    """``happens`` just before the function ``name`` of the module runs for the ``at``-th time."""
    real, count = getattr(country, name), []

    def wrapped(*args):
        count.append(1)
        if len(count) == at:
            happens()
        return real(*args)

    monkeypatch.setattr(country, name, wrapped)


@pytest.mark.parametrize("name", ["find_file", "read_day"])
def test_extract_never_takes_a_source_that_went_away_for_days_without_a_file(
    tmp_path, monkeypatch, name
):
    source, out = a_store(tmp_path)
    before = contents(out)
    assert json.loads(before["2026-11-03.json"]) == {"day": "2026-11-03", "file": False}
    going(monkeypatch, name, lambda: source.rename(tmp_path / "away"))
    said: list[str] = []
    with pytest.raises(durable.StoreGone):
        country.extract([source], {"Q128581", "Q1"}, FIRST, LAST, out, said.append)
    after = contents(out)
    assert after.keys() == before.keys()  # no extract was removed
    changed = {n for n in after if after[n] != before[n]}
    assert changed == {"2026-11-01.json", "2026-11-01.parquet"}  # the one day read before
    assert said == [
        "country: stopped at 2026-11-02, 1 days read: the store cannot be written: the drive may "
        "have gone away. The next start reads only the days left."
    ]
    monkeypatch.undo()
    (tmp_path / "away").rename(source)
    again = country.extract([source], {"Q128581", "Q1"}, FIRST, LAST, out, lambda m: None)
    assert again == {"skipped": 1, "read": 2, "no_file": 1}


def test_extract_stops_when_its_own_folder_goes(tmp_path, monkeypatch):
    source, out = a_store(tmp_path)
    going(monkeypatch, "read_day", lambda: out.rename(tmp_path / "away"))
    with pytest.raises(durable.StoreGone):
        country.extract([source], {"Q128581", "Q1"}, FIRST, LAST, out, lambda m: None)
    assert not out.exists()


def test_a_source_that_was_never_there_is_not_one_that_went(tmp_path):
    source, out = a_store(tmp_path)
    never = tmp_path / "never"
    tally = country.extract([never, source], {"Q128581"}, FIRST, LAST, out, lambda m: None)
    assert tally == {"skipped": 3, "no_file": 1}


def test_a_source_link_with_nothing_behind_it_stops_the_extract_at_the_start(tmp_path):
    source, out = a_store(tmp_path)
    before = contents(out)
    link = tmp_path / "link"
    link.symlink_to(source)
    source.rename(tmp_path / "away")
    with pytest.raises(durable.StoreGone):
        country.extract([link], {"Q128581"}, FIRST, LAST, out, lambda m: None)
    assert contents(out) == before


def test_a_file_that_cannot_be_read_with_the_folders_there_is_still_an_error(tmp_path):
    source, out = a_store(tmp_path)
    (source / "2026-11-02.tsv").write_text(ROWS7.replace("412", "not a number"))
    with pytest.raises(pyarrow.lib.ArrowInvalid):
        country.extract([source], {"Q128581"}, FIRST, LAST, out, lambda m: None)


def test_the_command_stops_with_4_when_a_folder_goes(tmp_path, monkeypatch, drive):
    source = tmp_path / "data" / "external" / "country_project_page"
    source.mkdir(parents=True)
    for day in (6, 7, 8):
        (source / f"2023-02-0{day}.tsv").write_text(ROWS7)
    monkeypatch.setattr(cli, "set_qids", lambda root: {"Q128581"})
    going(monkeypatch, "read_day", drive.unplug)
    said: list[str] = []
    code = cli.main(["--root", str(tmp_path), "country", "extract"], say=said.append)
    assert code == 4 and len(said) == 2
    assert said[0].startswith("country: stopped at 2023-02-07, 1 days read: the store cannot be")
    assert said[1] == "stopped: the store cannot be written: the drive may have gone away."
    # a step that starts without the drive says so before it reads anything
    with pytest.raises(SystemExit, match=r"is the external drive mounted\?"):
        cli.main(["--root", str(tmp_path), "country", "extract"], say=said.append)
