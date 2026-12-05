"""The tracked covers: the family's size, and the Kaggle folder copies the tracked file."""

from __future__ import annotations

import hashlib
from pathlib import Path

from cancerpulse import release

ASSETS = Path(__file__).parents[1] / "assets"


def test_tracked_covers_are_the_family_size():
    for name in (release.COVER, release.KAGGLE_COVER):
        assert release.png_size(ASSETS / name) == release.COVER_SIZE


def test_the_two_covers_differ():
    a = hashlib.sha256((ASSETS / release.COVER).read_bytes()).hexdigest()
    b = hashlib.sha256((ASSETS / release.KAGGLE_COVER).read_bytes()).hexdigest()
    assert a != b
