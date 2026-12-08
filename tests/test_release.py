from __future__ import annotations

import gzip
import json
import re
import shutil
import struct
import zlib

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from cancerpulse import breaks, cli, release, starthere, tables
from tests.test_breaks import shift_file
from tests.test_tables import END, START, world  # noqa: F401 - the fixture

FACTS = {
    "draft": True, "frozen": 3, "review": "1 kept, 0 dropped",
    "topics_without_series": [("Q3", "x: its article is a redirect")],
    "left_out": {"not_articles": 1, "redirect": 1, "missing": 0, "not_language_editions": 0},
    "country": "", "calendar": {"read": "2026-12-04", "text": "one month."},
    "break_sums": {"2026-06-20": 0.97}, "gaps": [("bs.wikipedia", "2021-10-17")],
    "citation": "Kraishan, O. (2026). CancerPulse (Version {version}).",
}  # fmt: skip


def png(width: int, height: int, shade: int = 240) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    raw = b"".join(b"\x00" + bytes([shade]) * 3 * width for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))  # fmt: skip


def break_rows():
    out = []
    for day in breaks.DATES:
        for p, step in (("ca.wikipedia", 0.6), ("en.wikipedia", 0.98)):
            out.append({"date": day, "change": "c", "sources": "https://x", "project": p,
                        "totals_step": step, "totals_step_year_before": 1.0,
                        "totals_step_net_of_season": step, "topic_series_step": 0.5,
                        "topic_series_step_year_before": 1.0,
                        "topic_series_step_net_of_season": 0.5,
                        "automated_share_before": 0.2, "automated_share_after": 0.3})  # fmt: skip
    return out


@pytest.fixture
def assets(tmp_path):
    folder = tmp_path / "assets"
    folder.mkdir()
    (folder / release.COVER).write_bytes(png(1600, 800))
    (folder / release.KAGGLE_COVER).write_bytes(png(1600, 800, 200))
    return folder


@pytest.fixture
def made(world, tmp_path, assets):  # noqa: F811
    raw, build, topic_dir, cal = world
    tables.build_all(topic_dir, raw, build, cal, END, START, say=lambda m: None)
    citation = tmp_path / "CITATION.cff"
    citation.write_text("cff-version: 1.2.0\n")

    def make(name="0.1.0", previous=None, facts=FACTS, version=None):
        out = build / "release" / name
        manifest = release.build(build / "tables", out, version or name, END, "v1", facts, citation,
                                 assets, break_rows(), say=lambda m: None, previous=previous)  # fmt: skip
        return out, manifest

    return make, raw, assets


@pytest.fixture
def pack(made):
    make, raw, assets = made
    out, manifest = make()
    return out, manifest, raw, assets


def test_pack_is_complete_and_passes_the_check(pack):
    out, manifest, raw, assets = pack
    paths = {f["path"] for f in manifest["files"]}
    assert {"00_start_here.csv", "00_start_here.xlsx", "fields.csv", "known_breaks.csv",
            "LICENSES.md", "CITATION.cff", "cancerpulse_cover.png", "data/topics.parquet",
            "data/views_language_daily_2015.parquet", "data/totals_daily.parquet",
            "csv/topics.csv", "csv/views_language_daily/views_language_daily-2015.csv.gz",
            "csv/totals_daily/totals_daily-2015.csv.gz",
            "csv/views_country_daily/views_country_daily-2015.csv.gz"} <= paths  # fmt: skip
    assert "README.md" not in paths and "manifest.json" not in paths
    assert manifest["country_release_threshold"] == 90 and manifest["carried_over"] == 0
    assert all("content_sha256" in f for f in manifest["files"] if f["table"])
    assert release.check(out, raw, assets) == []
    card = (out / "README.md").read_text()
    assert card.startswith("---\nlicense: cc0-1.0")
    assert "Not medical advice" in card and "DRAFT" in card and "default: true" in card
    assert "Q3 (x: its article is a redirect)" in card and "bs" in card
    start = (out / "00_start_here.csv").read_text().splitlines()
    assert start[0] == ",".join(n for n, *_ in starthere.COLUMNS)
    assert len(start) - 1 == 2 * 1  # two topics, one month (July 2015)
    with gzip.open(out / "csv/totals_daily/totals_daily-2015.csv.gz", "rt") as fh:
        assert fh.readline().strip() == "date,project,views,views_automated"


def test_the_same_rows_give_the_same_bytes(made):
    make, _, _ = made
    first, a = make("0.1.0")
    again, b = make("0.1.0-again", version="0.1.0")
    assert (first / "README.md").read_bytes() == (again / "README.md").read_bytes()
    assert [(f["path"], f["sha256"]) for f in a["files"]] == [
        (f["path"], f["sha256"]) for f in b["files"]
    ]
    with gzip.open(
        made[0]("0.1.0-third")[0] / "csv/views_language_daily/views_language_daily-2015.csv.gz",
        "rb",
    ) as fh:
        assert fh.read().startswith(b"date,qid,project,views\n")


def test_a_later_version_carries_over_unchanged_files(made):
    make, _, _ = made
    first, _ = make("0.1.0")
    _, m = make("0.1.1", previous=first)
    data_files = [f for f in m["files"] if "content_sha256" in f]
    assert m["carried_over"] == len(data_files) and m["previous_version"] == "0.1.0"


def test_a_changed_file_is_written_again(made):
    make, _, _ = made
    first, m0 = make("0.1.0")
    entry = next(f for f in m0["files"] if f["path"] == "csv/topics.csv")
    manifest = json.loads((first / "manifest.json").read_text())
    for f in manifest["files"]:
        if f["path"] == "csv/topics.csv":
            f["content_sha256"] = "0" * 64
    (first / "manifest.json").write_text(json.dumps(manifest))
    _, m = make("0.1.1", previous=first)
    assert m["carried_over"] == len([f for f in m["files"] if "content_sha256" in f]) - 1
    assert next(f for f in m["files"] if f["path"] == "csv/topics.csv")["sha256"] == entry["sha256"]


def test_a_pack_is_built_once(pack, tmp_path, assets):
    out, _, _, _ = pack
    with pytest.raises(FileExistsError):
        release.build(out, out, "0.1.0", END, "v1", FACTS, tmp_path / "CITATION.cff", assets, [])


def test_check_needs_a_manifest(tmp_path):
    assert release.check(tmp_path) == ["manifest.json is missing"]


def _rewrite(path, text):
    path.write_text(text, encoding="utf-8")


def _card(pack, old, new):
    p = pack / "README.md"
    _rewrite(p, p.read_text().replace(old, new))


def _parquet_rows(pack, rel, change):
    t = pq.read_table(pack / rel)
    pq.write_table(change(t), pack / rel)


def _set(t, name, value):
    i = t.column_names.index(name)
    return t.set_column(
        i, t.schema.field(i), pa.array([value] * t.num_rows, t.schema.field(i).type)
    )


def _manifest(pack, change):
    m = json.loads((pack / "manifest.json").read_text())
    change(m)
    (pack / "manifest.json").write_text(json.dumps(m))


def _drop_file(pack, rel):
    def change(m):
        m["files"] = [f for f in m["files"] if f["path"] != rel]

    _manifest(pack, change)
    (pack / rel).unlink()


CHECK_CASES = [
    ("unlisted file", lambda p: (p / "data" / "Breast cancer.parquet").write_bytes(b"x"),
     "Breast cancer.parquet: not in the manifest"),
    ("README missing", lambda p: (p / "README.md").unlink(), "README.md: missing"),
    ("document missing", lambda p: _drop_file(p, "known_breaks.csv"),
     "known_breaks.csv: not in the pack"),
    ("listed but missing", lambda p: (p / "fields.csv").unlink(), "fields.csv: in the manifest but missing"),
    ("hash", lambda p: (p / "csv" / "calendar.csv").write_text("a\n"),
     "csv/calendar.csv: size or SHA-256 differs"),
    ("title name", lambda p: _manifest(p, lambda m: m["files"].append(
        {**m["files"][0], "path": "csv/Breast_cancer.csv"})) or shutil.copyfile(
        p / m_path(p), p / "csv/Breast_cancer.csv"), "a file name that is not a table name"),
    ("people file", lambda p: _manifest(p, lambda m: m["files"].append(
        {**next(f for f in m["files"] if f["path"] == "csv/topics.csv"),
         "path": "csv/patients.csv"})) or shutil.copyfile(p / "csv/topics.csv",
                                                          p / "csv/patients.csv"),
     "a file about people"),
    ("parquet rows", lambda p: _parquet_rows(p, "data/topics.parquet", lambda t: t.slice(0, 1)),
     "data/topics.parquet: 1 rows, the manifest says 2"),
    ("people column", lambda p: _parquet_rows(p, "data/calendar.parquet",
                                              lambda t: t.append_column("username", pa.array(["x"]))),
     "column 'username' is about people"),
    ("country below 90", lambda p: _parquet_rows(p, "data/views_country_daily.parquet",
                                                 lambda t: _set(t, "views_dp", 10)),
     "a country row below 90 views"),
    ("threshold column", lambda p: _parquet_rows(p, "data/views_country_daily.parquet",
                                                 lambda t: _set(t, "release_threshold", 1)),
     "release_threshold is not 90 on every row"),
    ("csv lines", lambda p: (p / "csv" / "series.csv").write_text("h\n"), "csv/series.csv: 0 CSV lines"),
    ("table rows", lambda p: _manifest(p, lambda m: m["rows"].update(topics=9)),
     "topics: 2 rows in Parquet, expected 9"),
    ("tables", lambda p: _manifest(p, lambda m: m["rows"].update(extra=0)),
     "not exactly the release tables"),
    ("excel rows", lambda p: _manifest(p, lambda m: [f.update(rows=2_000_000) for f in m["files"]
                                                     if f["path"] == "00_start_here.csv"]),
     "more rows than a spreadsheet holds"),
    ("draft", lambda p: _card(p, "DRAFT", "draft"), "not marked DRAFT"),
    ("notice", lambda p: _card(p, "Not medical advice", "no notice"), "'Not medical advice' is not at the top"),
    ("license", lambda p: _card(p, "license: cc0-1.0", "license: other"), "the license is not cc0-1.0"),
    ("threshold", lambda p: _card(p, "more than 90", "above 90"), "the 90-view threshold"),
    ("people", lambda p: _card(p, "collects no people", "is fine"), "no people are collected"),
    ("how to read", lambda p: _card(p, "R, Python or a database", "tools"), "how to read the daily tables"),
    ("rule_selected", lambda p: _card(p, "`rule_selected`", "rule"), "rule_selected label is not defined"),
    ("headings", lambda p: _card(p, "## Known breaks", "## Breaks"), "the headings are not"),
    ("default", lambda p: _card(p, "default: true", ""), "no default configuration"),
    ("licenses", lambda p: _rewrite(p / "LICENSES.md", "none"), "LICENSES.md: CC0 1.0"),
    ("fields threshold", lambda p: _rewrite(p / "fields.csv", "x"), "fields.csv: the country threshold"),
    ("fields rule", lambda p: _rewrite(p / "fields.csv", "release threshold (90 views 90 or more"),
     "fields.csv: the rule_selected label"),
    ("fields start", lambda p: _rewrite(p / "fields.csv", "release threshold (90 views 90 or more rule_selected ("),
     "a start-here column is not explained"),
    ("breaks columns", lambda p: _rewrite(p / "known_breaks.csv", "a,b\n1,2\n"), "not the known-breaks columns"),
    ("breaks dates", lambda p: _rewrite(p / "known_breaks.csv", (p / "known_breaks.csv").read_text()
                                        .replace("2025-03-15", "2025-03-16")), "not every known break"),
    ("cover size", lambda p: (p / "cancerpulse_cover.png").write_bytes(png(10, 10)), "not 1600 x 800"),
]  # fmt: skip


def m_path(pack):
    return "csv/topics.csv"


@pytest.mark.parametrize(
    ("name", "change", "message"), CHECK_CASES, ids=[c[0] for c in CHECK_CASES]
)
def test_each_check_rule_fails(pack, name, change, message):
    out, _, _, _ = pack
    change(out)
    problems = release.check(out)
    assert any(message in p for p in problems), problems


def test_workbook_rules_fail(pack):
    from openpyxl import Workbook

    out, _, _, _ = pack
    wb = Workbook()
    wb.active.title = "Read me"
    wb.save(out / "00_start_here.xlsx")
    problems = " ".join(release.check(out))
    assert "lacks the threshold or notice" in problems and "no 'Start here'" in problems


def test_cover_must_be_the_tracked_file(pack, assets):
    out, _, _, _ = pack
    (assets / release.COVER).write_bytes(png(1600, 800, 7))
    assert any("not the tracked cover" in p for p in release.check(out, assets=assets))


def test_final_card_has_no_draft(made):
    make, _, assets = made
    out, _ = make("0.1.0", facts={**FACTS, "draft": False})
    assert release.check(out, assets=assets, final=True) == []
    assert "still marked DRAFT" in " ".join(release.card_problems("DRAFT", final=True))
    assert any("not marked DRAFT" in p for p in release.check(out, assets=assets))


def test_a_correction_is_on_the_card_from_its_version_on_and_in_that_versions_manifest(made):
    make, _, assets = made
    final = {**FACTS, "draft": False}
    first, m0 = make("0.1.0", facts=final)
    assert "Corrections" not in (first / "README.md").read_text() and m0["corrections"] == []
    second, m1 = make("0.1.1", previous=first, facts=final)
    card = (second / "README.md").read_text()
    (sentence,) = m1["corrections"]
    assert sentence.startswith("Version 0.1.1 corrects three series (in two Wikipedias): ")
    assert "added the views of one old title twice" in sentence
    assert sentence.endswith("no other series and no other row changed.")
    # one paragraph under "Updates", before "Licenses"; the headings and the check are as before
    assert f"\n\n**Corrections.** {sentence}\n\n## Licenses" in card
    assert card.index("## Updates") < card.index("**Corrections.**") < card.index("## Licenses")
    assert release.check(second, assets=assets, final=True) == []
    # a later version's card still names it; its manifest carries only its own corrections
    third, m2 = make("0.1.2", previous=second, facts=final)
    assert sentence in (third / "README.md").read_text() and m2["corrections"] == []
    # a trial build of 0.1.1 is a build of 0.1.1
    assert release.corrections("0.1.1-dryrun-2026-12-08T2256Z") == [sentence]
    assert release.version_numbers("0.2.0") == (0, 2, 0) and release.version_numbers("x") == (
        0,
        0,
        0,
    )
    assert release.corrections("0.1.0", earlier=True) == []


def test_a_draft_card_is_refused_after_a_final_one(made):
    make, _, assets = made
    final, _ = make("0.1.0", facts={**FACTS, "draft": False})
    assert release.card_is_final(final) and not release.card_is_final(final / "no-pack")
    with pytest.raises(release.DraftAfterFinal, match="build it with --final"):
        make("0.1.1", previous=final)
    assert not (final.parent / "0.1.1").exists()  # refused before anything is written
    out, m = make("0.1.1", previous=final, facts={**FACTS, "draft": False})
    assert m["previous_version"] == "0.1.0" and release.card_is_final(out)
    assert release.check(out, assets=assets, final=True) == []


def test_a_draft_card_may_follow_a_draft_one(made):
    make, _, _ = made
    first, _ = make("0.1.0")
    out, _ = make("0.1.1", previous=first)
    assert not release.card_is_final(first) and "DRAFT" in (out / "README.md").read_text()


def test_the_command_line_refuses_a_draft_build_after_a_final_one(made, world, tmp_path):  # noqa: F811
    make, raw, assets = made
    _, build, topic_dir, _ = world
    make("0.1.0", facts={**FACTS, "draft": False})
    root = tmp_path / "root"
    (root / "data" / "topics").mkdir(parents=True)
    for link, target in ((root / "data" / "build", build), (root / "data" / "raw", raw),
                         (root / "data" / "topics" / "v1", topic_dir), (root / "assets", assets)):  # fmt: skip
        link.symlink_to(target, target_is_directory=True)
    (root / "CITATION.cff").write_text("cff-version: 1.2.0\n")
    for day in breaks.DATES:
        shift_file(build, day)
    said: list[str] = []
    argv = ["--root", str(root), "release", "build", "--version", "0.1.1", "--end",
            END.isoformat(), "--previous", str(build / "release" / "0.1.0")]  # fmt: skip
    assert cli.main(argv, say=said.append) == 1
    assert "build it with --final" in said[0] and said[-1] == "release build: refused"
    assert not (build / "release" / "0.1.1").exists()
    assert cli.main([*argv, "--final"], say=said.append) == 0
    assert release.card_is_final(build / "release" / "0.1.1")
    assert said[-1] == "release check: all rules pass"


def test_raw_names_are_ids(tmp_path):
    (tmp_path / "views" / "w" / "en.wikipedia").mkdir(parents=True)
    (tmp_path / "views" / "w" / "en.wikipedia" / "Q1.json.gz").write_bytes(b"")
    assert release.raw_name_problems(tmp_path) == []
    for i in range(6):
        (tmp_path / "views" / "w" / "en.wikipedia" / f"Breast_cancer{i}.json.gz").write_bytes(b"")
    found = release.raw_name_problems(tmp_path)
    assert len(found) == 5 and "not named by id" in found[0]


def test_fields_cover_every_column():
    rows = release.fields_rows()
    assert {(r[0], r[1]) for r in rows} >= {("views_country_daily", "views_dp"),
                                            ("00_start_here", "views_en"),
                                            ("known_breaks", "totals_step")}  # fmt: skip
    assert all(r[5] == "CC0 1.0" for r in rows)


def test_field_texts_name_no_version():
    """A field's text is the same in every version: the span's last day is in the manifest and
    on the card, not in the field list."""
    rows = release.fields_rows()
    last = next(r[3] for r in rows if (r[0], r[1]) == ("series", "last_day"))
    assert "the span's last day (span.end in manifest.json" in last
    assert not re.search(r"\d{4}-\d{2}-\d{2}", last)
    assert not [r[:2] for r in rows if re.search(r"\bversion \d|\b\d+\.\d+\.\d+\b", r[3])]


def test_png_size_refuses_other_files(tmp_path):
    (tmp_path / "x.png").write_bytes(b"GIF89a" + b"\0" * 30)
    with pytest.raises(ValueError):
        release.png_size(tmp_path / "x.png")


def test_breaks_text_names_the_lowest():
    s = breaks.summary(break_rows())
    text = release.breaks_text({"breaks": s, "break_sums": {"2026-06-20": 0.97}})
    assert "Catalan 0.60" in text and "0.970 at 2026-06-20" in text


def test_dataset_citation_from_the_software_one():
    software = ('# DRAFT: nothing released\ncff-version: 1.2.0\nmessage: "cite"\ntype: software\n'
                'title: "CancerPulse"\nversion: "0.0.1"\nlicense: Apache-2.0\n'
                'repository-code: "https://github.com/x/y"\n')  # fmt: skip
    got = release.dataset_citation(software, "0.1.0")
    assert "DRAFT" not in got and "type: dataset" in got and "license: CC0-1.0" in got
    assert [x for x in got.splitlines() if x.startswith("version:")] == ['version: "0.1.0"']
    assert f'url: "{release.HF_URL}"' in got and "repository-code" in got


def test_write_card_rewrites_only_the_card(pack):
    out, _, _, assets = pack
    before = (out / "manifest.json").read_bytes()
    text = release.write_card(out, out.parents[1] / "tables", {**FACTS, "draft": False},
                              break_rows())  # fmt: skip
    assert "DRAFT" not in text and "(Version 0.1.0)" in text
    flat = " ".join(text.split())
    assert "July 2015 holds 10 days" in flat, flat[:3000]
    assert "core Wikipedias, those with articles on 100 or more topics" in flat
    assert (out / "manifest.json").read_bytes() == before
    assert release.check(out, assets=assets, final=True) == []


def kaggle_folder(pack, tmp_path, description="About.", gaps=None):
    out, _, _, _ = pack
    folder = tmp_path / "k"
    names = release.kaggle(out, folder, "someone", description, gaps)
    return out, folder, names


def test_kaggle_folder(pack, tmp_path):
    out, folder, names = kaggle_folder(
        pack, tmp_path, "Version $version to $end: $rows_topics topics, $start_rows rows."
    )
    manifest = pack[1]
    assert names[0] == "00_start_here.csv" and "views_language_daily.csv" in names
    meta = json.loads((folder / "dataset-metadata.json").read_text())
    assert meta["description"] == f"Version 0.1.0 to {END}: 2 topics, 2 rows.\n"
    assert meta["id"] == "someone/cancerpulse" and meta["isPrivate"] is False
    assert release.kaggle_check(folder, out) == []
    lines = (folder / "views_language_daily.csv").read_text().splitlines()
    assert lines[0] == "date,qid,project,views"
    assert len(lines) - 1 == manifest["rows"]["views_language_daily"]
    with pytest.raises(FileExistsError):
        release.kaggle(out, folder, "someone", "About.")
    (folder / "extra.csv.gz").write_bytes(b"")
    (folder / "series.csv").write_text("h\n")
    problems = " ".join(release.kaggle_check(folder, out))
    assert "gzipped" in problems and "differ from the list" in problems
    assert "series.csv has 0 rows" in problems


def test_kaggle_folder_has_no_cover(pack, tmp_path):
    out, folder, names = kaggle_folder(pack, tmp_path)
    meta = json.loads((folder / "dataset-metadata.json").read_text())
    assert not set(names) & set(release.KAGGLE_COVER_NAMES) and "image" not in meta
    (folder / "dataset-cover-image.jpg").write_bytes(png(560, 280))
    assert any("a cover image" in p for p in release.kaggle_check(folder, out))
    (folder / "dataset-cover-image.jpg").unlink()
    (folder / "dataset-metadata.json").write_text(json.dumps({**meta, "image": "x.png"}))
    assert any("'image' key" in p for p in release.kaggle_check(folder, out))


def test_kaggle_folder_follows_the_live_visibility(pack, tmp_path):
    out, folder, _ = kaggle_folder(pack, tmp_path)
    meta = json.loads((folder / "dataset-metadata.json").read_text())
    assert meta["isPrivate"] is False
    (folder / "dataset-metadata.json").write_text(json.dumps({**meta, "isPrivate": True}))
    assert any("isPrivate" in p for p in release.kaggle_check(folder, out))


def test_kaggle_start_here_must_come_first(pack, tmp_path):
    out, folder, _ = kaggle_folder(pack, tmp_path)
    (folder / "00_start_here.csv").rename(folder / "zz.csv")
    assert any("not first" in p for p in release.kaggle_check(folder, out))


def test_kaggle_description_fills_the_partial_month(pack, tmp_path):
    _, folder, _ = kaggle_folder(pack, tmp_path, "$last_month holds $last_month_days days.")
    desc = json.loads((folder / "dataset-metadata.json").read_text())["description"]
    assert desc == "July 2015 holds 10 days.\n"


def test_kaggle_file_descriptions_are_filled_from_the_pack(pack, tmp_path):
    _, folder, _ = kaggle_folder(pack, tmp_path, gaps=[("bs.wikipedia", "2021-10-17"),
                                                       ("pa.wikipedia", "2021-10-17")])  # fmt: skip
    meta = json.loads((folder / "dataset-metadata.json").read_text())
    by_path = {r["path"]: r["description"] for r in meta["resources"]}
    assert [r["path"] for r in meta["resources"]] == [n for n, _ in release.KAGGLE_FILE_TEXTS]
    assert all("$" not in d for d in by_path.values())
    assert by_path["00_start_here.csv"].startswith(
        "Start here. One row per topic and month (2 rows)"
    )
    assert (
        "The last month is partial: July 2015 holds 10 days (see days)"
        in by_path["00_start_here.csv"]
    )
    assert by_path["topics.csv"].startswith(
        "One row per Wikidata item followed: 2 topics (1 cancers, 1 screening tests)"
    )
    assert "3 series in 2 Wikipedias" in by_path["series.csv"]
    assert "1 dated US events: 1 awareness months" in by_path["calendar.csv"]
    assert "for each of the 2 core Wikipedias" in by_path["known_breaks.csv"]
    assert "(2025-03-15, 2026-06-20 and 2026-10-26)" in by_path["known_breaks.csv"]
    assert "from 2015-07-03." in by_path["totals_daily.csv"]
    assert "No row on 2021-10-17 for 2 small Wikipedias" in by_path["totals_daily.csv"]
    assert f"from 2015-07-01 to {END} (19 rows)" in by_path["views_language_daily.csv"]


def test_kaggle_text_puts_each_paragraph_and_item_on_one_line():
    md = ("**Lead.** A paragraph that\nwraps over\nthree lines.\n\n## Heading\n\n"
          "- **one**: an item that\n  goes on.\n- two\n1. first\n   still first\n\n"
          "| a | b |\n|---|---|\n| 1 | 2 |\n\n```python\nx = 1\n  y = 2\n```\n")  # fmt: skip
    assert release.kaggle_text(md) == (
        "**Lead.** A paragraph that wraps over three lines.\n\n## Heading\n\n"
        "- **one**: an item that goes on.\n- two\n1. first still first\n\n"
        "| a | b |\n|---|---|\n| 1 | 2 |\n\n```python\nx = 1\n  y = 2\n```\n"
    )  # fmt: skip
    once = release.kaggle_text(md)
    assert release.kaggle_text(once) == once


def test_kaggle_metadata_carries_columns_sources_and_frequency(pack, tmp_path):
    _, folder, _ = kaggle_folder(
        pack, tmp_path, "A paragraph\nthat wraps.\n\n- an item\n  that wraps"
    )
    meta = json.loads((folder / "dataset-metadata.json").read_text())
    assert meta["description"] == "A paragraph that wraps.\n\n- an item that wraps\n"
    assert meta["expectedUpdateFrequency"] == "monthly"
    sources = meta["userSpecifiedSources"].splitlines()
    assert len(sources) == 4 and all(line.startswith("- ") for line in sources)
    assert f"to {END}" in sources[0] and "read on 2026-12-04" in sources[3]
    by_path = {r["path"]: r for r in meta["resources"]}
    total = 0
    for name in sorted(p.name for p in folder.glob("*.csv")):
        fields = by_path[name]["schema"]["fields"]
        header = (folder / name).read_text().splitlines()[0].split(",")
        assert [f["name"] for f in fields] == header, name
        assert all(f["description"] and "type" not in f for f in fields)
        total += len(fields)
    assert total == 81 and "schema" not in by_path["00_start_here.xlsx"]


def test_the_card_cites_the_zenodo_archive(pack):
    out, _, _, _ = pack
    card = (out / "README.md").read_text()
    assert f"https://doi.org/{release.ZENODO_CONCEPT_DOI} (all versions)" in card
