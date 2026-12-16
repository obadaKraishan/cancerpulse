"""Writes that reach the disk before the next step relies on them.

A file the operating system has accepted can still sit in memory, or in the drive's own cache,
for some seconds. If an external drive loses its USB connection in that time, the file is lost
although the run has moved on. These helpers flush a file, and the folder that names it, to the
device: on macOS with ``F_FULLFSYNC``, which also empties the drive's cache, and elsewhere with
``fsync``. A run records its progress only after its files are flushed, so a drop either stops
the run before progress moves (a resume fetches again) or leaves the file whole.

A drive can also go away for good in the middle of a run. Then no answer can be saved any more,
and every further request would be made for nothing. The loops that write to the store ask
:func:`require` before each step and after any error whether its folders are still there, and
stop with :class:`StoreGone` when one is not. The test is the folders, never the kind of error:
a missing drive, a refused connection and a cut answer can all be an ``OSError``.
"""

from __future__ import annotations

import errno
import os
from pathlib import Path
from typing import IO, Any

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows has no fcntl
    fcntl = None  # type: ignore[assignment]

_FOLDER_SKIP = {errno.EINVAL, errno.ENOTSUP, errno.EBADF, errno.EACCES}


class StoreGone(RuntimeError):
    """A folder that the run writes to is not there any more (its drive was disconnected)."""

    def __init__(self) -> None:
        super().__init__("the store cannot be written: the drive may have gone away.")


def there(*folders: Path | str) -> bool:
    """Every folder resolves to a directory. False for a link with nothing behind it, and when
    the system cannot say (a drive that is going away can answer with an input/output error)."""
    return all(os.path.isdir(folder) for folder in folders)


def require(*folders: Path | str) -> None:
    """Raise :class:`StoreGone` unless every folder is there."""
    if not there(*folders):
        raise StoreGone


def make(*folders: Path | str) -> None:
    """Make the folders a run writes to, at its start: from then on, one that is not there has
    gone. A link with nothing behind it cannot be made, and raises :class:`StoreGone`."""
    for folder in folders:
        try:
            Path(folder).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise StoreGone from exc


def flush_fd(fd: int) -> None:
    """Flush one open file descriptor to the device."""
    full = getattr(fcntl, "F_FULLFSYNC", None) if fcntl is not None else None
    if full is not None:
        try:
            fcntl.fcntl(fd, full)
            return
        except OSError:
            pass  # a file system without it (some network shares): fall back to fsync
    os.fsync(fd)


def flush_file(fh: IO[Any]) -> None:
    """Flush an open file object: Python's buffer, then the operating system's."""
    fh.flush()
    flush_fd(fh.fileno())


def flush_path(path: Path | str) -> None:
    """Flush a closed file by path."""
    fd = os.open(path, os.O_RDONLY)
    try:
        flush_fd(fd)
    finally:
        os.close(fd)


def flush_folder(path: Path | str) -> None:
    """Flush a folder's entries, so a rename inside it is on the disk.

    Skipped where folders cannot be opened or flushed (Windows, some network shares).
    """
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:  # pragma: no cover - Windows cannot open a folder
        return
    try:
        flush_fd(fd)
    except OSError as exc:
        if exc.errno not in _FOLDER_SKIP:
            raise
    finally:
        os.close(fd)


def publish(tmp: Path, dest: Path, *, replace: bool = False, read_only: bool = False) -> None:
    """Flush ``tmp``, move it to ``dest`` and flush the folder.

    ``replace`` allows an existing ``dest`` (state files); otherwise ``dest`` must not exist
    (raw files are written once). ``read_only`` makes the file read-only after the move.
    """
    if not replace and dest.exists():
        raise FileExistsError(f"{dest} exists. Raw files are written once and never replaced.")
    flush_path(tmp)
    if replace:
        tmp.replace(dest)
    else:
        tmp.rename(dest)
    if read_only:
        dest.chmod(0o444)
    flush_folder(dest.parent)
