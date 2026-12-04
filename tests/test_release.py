from __future__ import annotations

import json

import pytest

from cancerpulse import cover, release, tables
from tests.test_tables import END, START, world  # noqa: F401 - the fixture

FACTS = {"kinds": "1 cancer, 1 screening", "topics": 2, "series": "3", "wikipedias": 2,
         "review": "1 kept, 0 changed, 0 dropped", "renames": "1 checked", "country": "",
         "calendar": "", "shift": "", "open_points": "1. none"}  # fmt: skip


@pytest.fixture
def pack(world, tmp_path):  # noqa: F811
    raw, build, topic_dir, cal = world
    tables.build_all(topic_dir, raw, build, cal, END, START, say=lambda m: None)
    citation = tmp_path / "CITATION.cff"
    citation.write_text("cff-version: 1.2.0\n")
    out = build / "release" / "0.1.0"
    manifest = release.build(build / "tables", out, "0.1.0", END, "v1", FACTS, citation,
                             say=lambda m: None, sample_days=5)  # fmt: skip
    return out, manifest, raw


def test_pack_is_complete_and_passes_the_check(pack):
    out, manifest, raw = pack
    paths = {f["path"] for f in manifest["files"]}
    assert {"README.md", "LICENSES.md", "CITATION.cff", "fields.csv", "cover.png",
            "00_start_here.csv", "00_start_here.xlsx", "data/topics.parquet",
            "csv/views_language_daily_2015.csv",
            "data/views_language_daily_2015.parquet"} <= paths  # fmt: skip
    assert manifest["draft"] is True and manifest["country_release_threshold"] == 90
    assert release.check(out, raw) == []
    card = (out / "README.md").read_text()
    assert card.startswith("---\nlicense: cc0-1.0")
    assert "Not medical advice" in card and "DRAFT" in card
    start = (out / "00_start_here.csv").read_text().splitlines()
    assert start[0].replace('"', "").startswith("qid,kind,name,wikipedias,few_wikipedias,views_all")


def test_check_finds_broken_rules(pack):
    out, _manifest, _raw = pack
    (out / "README.md").write_text("no notice here", encoding="utf-8")
    (out / "data" / "Breast cancer.parquet").write_bytes(b"x")
    (out / "csv" / "calendar.csv").write_text("a\n")
    problems = " ".join(release.check(out))
    assert "not marked DRAFT" in problems
    assert "Not medical advice" in problems
    assert "Breast cancer.parquet: not in the manifest" in problems
    assert "csv/calendar.csv: size or SHA-256 differs" in problems
    assert "90-view threshold" in problems


def test_check_needs_a_manifest(tmp_path):
    assert release.check(tmp_path) == ["manifest.json is missing"]


def test_a_pack_is_built_once(pack, tmp_path):
    out, _, _ = pack
    with pytest.raises(FileExistsError):
        release.build(out, out, "0.1.0", END, "v1", FACTS, tmp_path / "CITATION.cff")


def test_raw_names_are_ids(tmp_path):
    (tmp_path / "views" / "w" / "en.wikipedia").mkdir(parents=True)
    (tmp_path / "views" / "w" / "en.wikipedia" / "Q1.json.gz").write_bytes(b"")
    assert release.raw_name_problems(tmp_path) == []
    (tmp_path / "views" / "w" / "en.wikipedia" / "Breast_cancer.json.gz").write_bytes(b"")
    assert "not named by id" in release.raw_name_problems(tmp_path)[0]


def test_fields_cover_every_column():
    rows = release.fields_rows()
    assert {(r[0], r[1]) for r in rows} >= {("views_country_daily", "views_dp")}
    assert all(r[5] == "CC0 1.0" for r in rows)


def test_cover_is_the_tracked_file():
    assert cover.TRACKED.read_bytes() == cover.render()
    assert cover.png_size(cover.TRACKED) == (560, 280)


def test_manifest_lists_hashes(pack):
    out, manifest, _ = pack
    on_disk = json.loads((out / "manifest.json").read_text())
    assert on_disk["files"] == manifest["files"]
    assert all(len(f["sha256"]) == 64 for f in manifest["files"])
