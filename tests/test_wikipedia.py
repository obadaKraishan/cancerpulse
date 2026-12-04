"""Wikidata entities and queries, and the Wikipedia helpers, on invented answers. No network."""

from __future__ import annotations

import pytest

from cancerpulse import wikidata, wikipedia
from cancerpulse.client import SourceBlocked
from tests.conftest import FakeResponse


def claim(value, rank="normal"):
    return {"rank": rank, "mainsnak": {"datavalue": {"value": value}}}


def test_truthy_values_reads_items_and_strings_by_rank():
    entity = {
        "claims": {
            "P494": [claim("C50"), claim("C50.9", "deprecated")],
            "P31": [claim({"id": "Q12136"}), claim({"id": "Q929833"}, "preferred")],
            "P486": [{"rank": "normal", "mainsnak": {"snaktype": "novalue"}}],
        }
    }
    assert wikidata.truthy_values(entity, "P494") == ["C50"]
    assert wikidata.truthy_values(entity, "P31") == ["Q929833"]
    assert wikidata.truthy_values(entity, "P486") == []
    assert wikidata.truthy_values({}, "P494") == []


def test_entities_batches_and_keeps_merged_items_under_the_id_asked(make_client):
    def handler(m, u, p, h):
        assert p["action"] == "wbgetentities" and p["maxlag"] == 5
        ids = p["ids"].split("|")
        assert len(ids) <= 50
        ents = {}
        for i in ids:
            if i == "Q2":
                ents[i] = {"id": "Q2", "missing": ""}
            elif i == "Q3":
                ents[i] = {"id": "Q30", "labels": {}}
            else:
                ents[i] = {"id": i, "labels": {"en": {"value": f"label {i}"}}}
        return FakeResponse(200, {"entities": ents})

    client, session = make_client(handler)
    qids = ["Q1", "Q2", "Q3"] + [f"Q{n}" for n in range(100, 160)]
    got = wikidata.entities(client, qids)
    assert len(session.calls) == 2
    assert "Q2" not in got
    assert got["Q3"]["redirected_to"] == "Q30"
    assert got["Q1"]["labels"]["en"]["value"] == "label Q1"


def test_sparql_shortens_item_uris_and_sends_the_accept_header(make_client):
    body = {
        "results": {
            "bindings": [
                {
                    "item": {"type": "uri", "value": "http://www.wikidata.org/entity/Q128581"},
                    "icd": {"type": "literal", "value": "C50"},
                    "page": {"type": "uri", "value": "https://en.wikipedia.org/wiki/X"},
                }
            ]
        }
    }
    client, session = make_client(lambda m, u, p, h: FakeResponse(200, body))
    rows = wikidata.sparql(client, "SELECT ...")
    assert rows == [{"item": "Q128581", "icd": "C50", "page": "https://en.wikipedia.org/wiki/X"}]
    _method, url, params, headers = session.calls[0]
    assert url == wikidata.SPARQL_ENDPOINT
    assert params == {"query": "SELECT ...", "format": "json"}
    assert headers["Accept"] == "application/sparql-results+json"


def test_sparql_refusal_stops(make_client):
    client, _ = make_client(lambda m, u, p, h: FakeResponse(403, {}))
    with pytest.raises(SourceBlocked):
        wikidata.sparql(client, "SELECT ...")


def test_langlinks_follow_redirects_and_continuation(make_client):
    answers = [
        {
            "continue": {"llcontinue": "1|fr", "continue": "||"},
            "query": {
                "redirects": [{"from": "Breast carcinoma", "to": "Breast cancer"}],
                "pages": [
                    {"title": "Breast cancer", "langlinks": [{"lang": "de", "title": "Brustkrebs"}]}
                ],
            },
        },
        {
            "query": {
                "redirects": [{"from": "Breast carcinoma", "to": "Breast cancer"}],
                "pages": [
                    {
                        "title": "Breast cancer",
                        "langlinks": [{"lang": "fr", "title": "Cancer du sein"}],
                    },
                    {"title": "Nowhere", "missing": True},
                ],
            }
        },
    ]
    client, session = make_client(lambda m, u, p, h: FakeResponse(200, answers.pop(0)))
    got = wikipedia.langlinks(client, "en.wikipedia", ["Breast carcinoma", "Nowhere"])
    assert got == {
        "Breast carcinoma": {"de": "Brustkrebs", "fr": "Cancer du sein"},
        "Nowhere": {},
    }
    assert session.calls[1][2]["llcontinue"] == "1|fr"
    assert session.calls[0][2]["lllimit"] == "max"


def test_redirects_list_article_namespace_redirects(make_client):
    body = {
        "query": {
            "normalized": [{"from": "lung cancer", "to": "Lung cancer"}],
            "pages": [
                {
                    "title": "Lung cancer",
                    "redirects": [{"title": "Lung carcinoma"}, {"title": "Cancer of the lung"}],
                }
            ],
        }
    }
    client, session = make_client(lambda m, u, p, h: FakeResponse(200, body))
    got = wikipedia.redirects(client, "en.wikipedia", ["lung cancer"])
    assert got == {"lung cancer": ["Cancer of the lung", "Lung carcinoma"]}
    assert session.calls[0][2]["rdnamespace"] == "0"


def test_moves_from_a_title(make_client):
    body = {
        "query": {
            "logevents": [
                {
                    "logpage": 42,
                    "title": "Cancer immunotherapy (old)",
                    "timestamp": "2019-05-01T10:00:00Z",
                    "params": {"target_title": "Cancer immunotherapy", "target_ns": 0},
                }
            ]
        }
    }
    client, session = make_client(lambda m, u, p, h: FakeResponse(200, body))
    got = wikipedia.moves_from(client, "en.wikipedia", "Cancer immunotherapy (old)")
    assert got == [
        {
            "page_id": 42,
            "from_title": "Cancer immunotherapy (old)",
            "to_title": "Cancer immunotherapy",
            "to_ns": 0,
            "timestamp": "2019-05-01T10:00:00Z",
        }
    ]
    params = session.calls[0][2]
    assert params["letype"] == "move" and params["letitle"] == "Cancer immunotherapy (old)"
