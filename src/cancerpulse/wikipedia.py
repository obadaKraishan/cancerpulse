"""Facts about articles from each Wikipedia's own Action API.

- :func:`langlinks`: an article's titles in other languages, as the wiki lists them (these
  links come from Wikidata's sitelinks, so they are the fallback when Wikidata is lagged).
- :func:`redirects`: the redirects that lead to an article now.
- :func:`moves_from`: the move-log entries whose source is a given title, so an old title of a
  moved article can be told apart from a redirect made for another spelling.

Every call goes through :class:`~cancerpulse.client.WikimediaClient` (one request at a time,
``maxlag=5``, logged). Titles go 50 to a request.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from cancerpulse.client import WikimediaClient
from cancerpulse.wikidata import BATCH, api_for_project


def _chunks(items: list[str], size: int = BATCH) -> Iterable[list[str]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def _canonical(query: dict[str, Any]) -> dict[str, str]:
    """Map each title asked for to the page title the API answered with."""
    normalized = {n["from"]: n["to"] for n in query.get("normalized", [])}
    redirected = {r["from"]: r["to"] for r in query.get("redirects", [])}
    out = {}
    for asked, to in normalized.items():
        out[asked] = redirected.get(to, to)
    for asked, to in redirected.items():
        out.setdefault(asked, to)
    return out


def _paged_query(
    client: WikimediaClient, project: str, params: dict[str, Any]
) -> Iterable[dict[str, Any]]:
    """Yield each answer's ``query`` part, following ``continue`` until the last page."""
    cont: dict[str, Any] = {}
    while True:
        data = client.action_api(api_for_project(project), {**params, **cont})
        yield data.get("query", {})
        if "continue" not in data:
            return
        cont = data["continue"]


def langlinks(
    client: WikimediaClient, project: str, titles: Iterable[str]
) -> dict[str, dict[str, str]]:
    """For each title asked for, ``{language code: title}`` of its interlanguage links."""
    asked = list(dict.fromkeys(titles))
    out: dict[str, dict[str, str]] = {t: {} for t in asked}
    for chunk in _chunks(asked):
        by_page: dict[str, dict[str, str]] = {}
        canonical: dict[str, str] = {}
        for query in _paged_query(
            client,
            project,
            {"action": "query", "titles": "|".join(chunk), "redirects": "1",
             "prop": "langlinks", "lllimit": "max"},
        ):  # fmt: skip
            canonical.update(_canonical(query))
            for page in query.get("pages", []):
                links = by_page.setdefault(page["title"], {})
                for link in page.get("langlinks", []):
                    links[link["lang"]] = link["title"]
        for title in chunk:
            out[title] = by_page.get(canonical.get(title, title), {})
    return out


def redirects(client: WikimediaClient, project: str, titles: Iterable[str]) -> dict[str, list[str]]:
    """For each title asked for, the article-namespace redirects that lead to it now."""
    asked = list(dict.fromkeys(titles))
    out: dict[str, list[str]] = {t: [] for t in asked}
    for chunk in _chunks(asked):
        by_page: dict[str, list[str]] = {}
        canonical: dict[str, str] = {}
        for query in _paged_query(
            client,
            project,
            {"action": "query", "titles": "|".join(chunk), "redirects": "1",
             "prop": "redirects", "rdnamespace": "0", "rdprop": "title", "rdlimit": "max"},
        ):  # fmt: skip
            canonical.update(_canonical(query))
            for page in query.get("pages", []):
                found = by_page.setdefault(page["title"], [])
                found.extend(r["title"] for r in page.get("redirects", []))
        for title in chunk:
            out[title] = sorted(set(by_page.get(canonical.get(title, title), [])))
    return out


def moves_from(client: WikimediaClient, project: str, title: str) -> list[dict[str, Any]]:
    """Move-log entries whose source is ``title``, oldest first.

    A redirect whose title appears here as the source of a move to the article was the
    article's own title before that date; a redirect without such an entry was made for
    another spelling and never held the article.
    """
    entries = []
    for query in _paged_query(
        client,
        project,
        {"action": "query", "list": "logevents", "letype": "move", "letitle": title,
         "ledir": "newer", "lelimit": "max", "leprop": "ids|title|timestamp|details"},
    ):  # fmt: skip
        for ev in query.get("logevents", []):
            params = ev.get("params", {})
            entries.append(
                {
                    "page_id": ev.get("logpage"),
                    "from_title": ev.get("title"),
                    "to_title": params.get("target_title"),
                    "to_ns": params.get("target_ns"),
                    "timestamp": ev.get("timestamp"),
                }
            )
    return entries
