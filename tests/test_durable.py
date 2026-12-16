"""The store's folders: there, gone, or not made yet."""

from __future__ import annotations

import os

import pytest

from cancerpulse import durable

GONE = "the store cannot be written: the drive may have gone away."


def test_a_folder_is_there_until_its_drive_goes(drive):
    assert durable.there(drive.raw, drive.build)
    durable.require(drive.raw, drive.build)
    drive.unplug()
    assert os.path.lexists(drive.raw)  # the link stays, with nothing behind it
    assert not durable.there(drive.raw)
    with pytest.raises(durable.StoreGone) as caught:
        durable.require(drive.raw)
    assert str(caught.value) == GONE and not isinstance(caught.value, OSError)
    drive.plug_in()
    durable.require(drive.raw, drive.build)


def test_one_folder_that_has_gone_is_enough(tmp_path):
    assert durable.there(tmp_path) and not durable.there(tmp_path, tmp_path / "gone")


def test_a_folder_the_system_cannot_answer_for_is_not_there(tmp_path):
    unanswerable = tmp_path / ("x" * 5000)  # stat fails with an error that is not "not found"
    with pytest.raises(OSError):
        os.stat(unanswerable)
    assert not durable.there(unanswerable)


def test_make_makes_a_new_folder_and_refuses_a_link_with_nothing_behind_it(tmp_path, drive):
    new = tmp_path / "a" / "b"
    durable.make(new, new)  # one that exists is fine
    assert new.is_dir()
    drive.unplug()
    with pytest.raises(durable.StoreGone):
        durable.make(drive.build / "update")
    assert not drive.folder.exists()
