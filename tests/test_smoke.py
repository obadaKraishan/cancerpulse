"""Smoke test: the package imports, and its version matches the installed package's metadata."""

from importlib.metadata import version

import cancerpulse


def test_version() -> None:
    assert cancerpulse.__version__ == "0.1.0"
    assert version("cancerpulse") == cancerpulse.__version__
