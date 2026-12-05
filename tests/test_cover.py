from __future__ import annotations

from datetime import date

import pytest

from cancerpulse import cover, release, tables
from tests.test_tables import END, START, world  # noqa: F401 - the fixture


def test_smooth_and_scale():
    assert cover.smooth([None, 2, 4, 6], days=3) == [None, 3.0, 4.0, 5.0]
    assert cover.scaled([None, 1.0, 4.0]) == [None, 0.25, 1.0]
    assert cover.scaled([None]) == [None]


def test_ridges_and_both_covers(world, tmp_path):  # noqa: F811
    pytest.importorskip("matplotlib")
    raw, build, topic_dir, cal = world
    tables.build_all(topic_dir, raw, build, cal, END, START, say=lambda m: None)
    lines = cover.ridges(build / "tables", START, END, n=5)
    assert [r.qid for r in lines] == ["Q1"]  # the only cancer read in English
    assert lines[0].values[0] is not None and max(v for v in lines[0].values if v) == 1.0
    plain = cover.draw(tmp_path / "k.png", lines, START, False)
    text = cover.draw(tmp_path / "c.png", lines, START, True, caption="c " * 300, source="s")
    assert release.png_size(plain) == release.png_size(text) == (1600, 800)
    assert plain.read_bytes() != text.read_bytes()


def test_fonts_must_be_found(tmp_path):
    pytest.importorskip("matplotlib")
    with pytest.raises(FileNotFoundError):
        cover.draw(tmp_path / "x.png", [], date(2015, 7, 1), False, font_dir=tmp_path)
