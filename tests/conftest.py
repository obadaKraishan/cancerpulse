"""Shared fakes. Tests never touch the network: HTTP goes to a FakeSession."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import pytest
import requests

from cancerpulse.client import Budget, UsageLog, WikimediaClient


class FakeResponse:
    def __init__(
        self,
        status: int = 200,
        body: Any = None,
        headers: dict[str, str] | None = None,
        content: bytes | None = None,
        url: str = "",
    ) -> None:
        self.status_code = status
        self.headers = headers or {}
        self.url = url
        if content is not None:
            self.content = content
        elif body is None:
            self.content = b""
        else:
            self.content = json.dumps(body).encode()

    @property
    def text(self) -> str:
        return self.content.decode("utf-8")

    def json(self) -> Any:
        return json.loads(self.content)

    def iter_content(self, chunk_size: int = 1) -> Any:
        for start in range(0, len(self.content), chunk_size):
            yield self.content[start : start + chunk_size]

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            err = requests.HTTPError(f"HTTP {self.status_code}")
            err.response = self  # type: ignore[assignment]
            raise err


Handler = Callable[[str, str, dict[str, Any], dict[str, str]], FakeResponse]


class FakeSession:
    """Answers each request with ``handler(method, url, params, headers)``."""

    def __init__(self, handler: Handler) -> None:
        self.handler = handler
        self.calls: list[tuple[str, str, dict[str, Any], dict[str, str]]] = []

    def request(
        self,
        method: str,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
        stream: bool = False,
    ) -> FakeResponse:
        params = dict(params or {})
        headers = dict(headers or {})
        self.calls.append((method, url, params, headers))
        resp = self.handler(method, url, params, headers)
        if not resp.url:
            resp.url = url + (("?" + urlencode(params)) if params else "")
        return resp


@pytest.fixture
def make_client(tmp_path: Any) -> Callable[..., tuple[WikimediaClient, FakeSession]]:
    def make(handler: Handler, budget: Budget | None = None, **kwargs: Any) -> Any:
        session = FakeSession(handler)
        sleeps: list[float] = []
        client = WikimediaClient(
            UsageLog(tmp_path / "usage_log.csv"),
            budget=budget,
            session=session,
            sleep=sleeps.append,
            clock=lambda: "2026-11-13T15:00:00Z",
            **kwargs,
        )
        client.sleeps = sleeps  # type: ignore[attr-defined]
        return client, session

    return make


class Drive:
    """A store on a drive that can go away: ``data/raw`` and ``data/build`` are links to folders
    on it, and ``unplug`` leaves both links with nothing behind them."""

    def __init__(self, root: Path) -> None:
        self.folder, self.away = root / "drive", root / "drive-away"
        self.raw, self.build = root / "data" / "raw", root / "data" / "build"
        self.raw.parent.mkdir()
        for link in (self.raw, self.build):
            (self.folder / link.name).mkdir(parents=True)
            link.symlink_to(self.folder / link.name)

    def unplug(self) -> None:
        self.folder.rename(self.away)

    def plug_in(self) -> None:
        self.away.rename(self.folder)

    def during(self, call: int, handler: Handler) -> Handler:
        """``handler``, with the drive gone while call number ``call`` is being answered."""
        return during(call, self.unplug, handler)


def during(call: int, happens: Callable[[], Any], handler: Handler) -> Handler:
    count = 0

    def answer(*request: Any) -> FakeResponse:
        nonlocal count
        count += 1
        if count == call:
            happens()
        return handler(*request)

    return answer


@pytest.fixture
def drive(tmp_path: Path) -> Drive:
    return Drive(tmp_path)


@pytest.fixture(autouse=True)
def _private_lock_file(tmp_path: Any, monkeypatch: Any) -> None:
    """Tests never touch the shared Wikimedia lock in the user's cache folder."""
    monkeypatch.setenv("WIKIMEDIA_LOCK_FILE", str(tmp_path / "wikimedia.lock"))
    monkeypatch.setenv("CANCERPULSE_PACE_FILE", str(tmp_path / "analytics.pace"))
