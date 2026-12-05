"""The topic set and the records, on invented query answers. No network."""

from __future__ import annotations

import json
from datetime import date

import pytest
from pydantic import ValidationError

from cancerpulse import topics
from cancerpulse.models import CalendarEvent, PublicFigureDiagnosis, Topic
from tests.conftest import FakeResponse

MODEL = "claude-opus-5-5 (Anthropic; proprietary)"


def test_project_and_title_of_an_article_url():
    url = "https://de.wikipedia.org/wiki/Brustkrebs_%28Mann%29"
    assert topics.project_of(url) == "de.wikipedia"
    assert topics.title_of(url) == "Brustkrebs (Mann)"
    assert topics.project_of("https://de.wikiquote.org/wiki/X") is None
    assert topics.project_of("https://zh-yue.wikipedia.org/wiki/X") == "zh-yue.wikipedia"


def test_collect_articles_groups_codes_and_titles():
    rows = [
        {"item": "Q128581", "label": "breast cancer", "icd10": "C50", "icd10cm": "",
         "icd11": "2C6Z", "article": "https://en.wikipedia.org/wiki/Breast_cancer",
         "title": "Breast cancer"},
        {"item": "Q128581", "icd10": "C50", "article": "https://de.wikipedia.org/wiki/Brustkrebs",
         "title": "Brustkrebs"},
        {"item": "Q5", "icd10cm": "C00", "article": "https://en.wikiquote.org/wiki/X"},
    ]  # fmt: skip
    items = topics.collect_articles(rows)
    assert items["Q128581"]["titles"] == {
        "en.wikipedia": "Breast cancer",
        "de.wikipedia": "Brustkrebs",
    }
    assert items["Q128581"]["icd11"] == {"2C6Z"}
    assert items["Q5"]["titles"] == {}


def test_cancer_topics_skip_items_without_articles_excluded_items_and_templates():
    items = {
        "Q2": {"label": "lip cancer", "icd10": set(), "icd10cm": {"C00"}, "icd11": set(),
               "titles": {"en.wikipedia": "Lip cancer"}},
        "Q1": {"label": "breast cancer", "icd10": {"C50"}, "icd10cm": set(), "icd11": set(),
               "titles": {"en.wikipedia": "Breast cancer", "de.wikipedia": "Brustkrebs"}},
        "Q3": {"label": "x", "icd10": set(), "icd10cm": set(), "icd11": {"2A00"},
               "titles": {"fr.wikipedia": "X"}},
        "Q4": {"label": "no article", "icd10": {"C01"}, "icd10cm": set(), "icd11": set(),
               "titles": {}},
        "Q5": {"label": "Template:Tumors", "icd10": {"C80"}, "icd10cm": set(), "icd11": set(),
               "titles": {"en.wikipedia": "Template:Tumors"}},
        "Q6": {"label": "hippocampus", "icd10": set(), "icd10cm": {"C71"}, "icd11": set(),
               "titles": {"en.wikipedia": "Hippocampus"}},
    }  # fmt: skip
    got = topics.cancer_topics(items, {"Q6": "not a cancer"})
    assert [t.qid for t in got] == ["Q1", "Q2", "Q3"]
    assert [t.selected_by for t in got] == ["icd10_c", "icd10cm_c", "icd11_malignant"]
    assert got[0].wikipedias == 2 and got[0].en_title == "Breast cancer"
    assert got[2].en_title is None


def test_seed_topics_resolve_skip_duplicates_and_report_misses():
    seed = [
        {"kind": "screening", "en_title": "Mammogram", "note": ""},
        {"kind": "screening", "en_title": "Mammography", "note": ""},
        {"kind": "cancer", "en_title": "Breast cancer", "note": ""},
        {"kind": "screening", "en_title": "Nowhere test", "note": ""},
    ]
    resolved = {
        "Mammogram": topics.Resolved("Mammogram", "Mammography", 1, "Q324634", True),
        "Mammography": topics.Resolved("Mammography", "Mammography", 1, "Q324634", False),
        "Breast cancer": topics.Resolved("Breast cancer", "Breast cancer", 2, "Q128581", False),
        "Nowhere test": topics.Resolved("Nowhere test", "Nowhere test", None, None, False),
    }
    items = {"Q324634": {"label": "mammography", "titles": {"en.wikipedia": "Mammography"}}}
    got, missing = topics.seed_topics(seed, resolved, items, taken={"Q128581"})
    assert [(t.qid, t.kind, t.en_title, t.wikipedias) for t in got] == [
        ("Q324634", "screening", "Mammography", 1)
    ]
    assert got[0].provenance == "llm_generated_unreviewed" and got[0].model
    assert missing == ["Nowhere test"]


def test_read_seed_refuses_unknown_kinds(tmp_path):
    path = tmp_path / "seed.csv"
    path.write_text("kind,en_title,note\nvaccine,HPV vaccine,\n", encoding="utf-8")
    with pytest.raises(ValueError, match="vaccine"):
        topics.read_seed(path)
    path.write_text("kind,en_title,note\ntreatment,Chemotherapy,\ndrug,,\n", encoding="utf-8")
    assert topics.read_seed(path) == [{"kind": "treatment", "en_title": "Chemotherapy", "note": ""}]


def test_topics_round_trip_and_language_counts(tmp_path):
    rows = [
        Topic(qid="Q1", kind="cancer", label_en="a", en_title="A", icd10=("C50", "C50.9"),
              wikipedias=2, selected_by="icd10_c", provenance="rule_selected"),
        Topic(qid="Q2", kind="drug", en_title="B", wikipedias=1, selected_by="seed_list",
              provenance="llm_generated_unreviewed", model=MODEL),
    ]  # fmt: skip
    topics.write_topics(tmp_path / "t.csv", rows)
    assert topics.read_topics(tmp_path / "t.csv") == rows
    counts = topics.language_counts(rows, {"Q1": {"en.wikipedia": "A", "de.wikipedia": "A"},
                                           "Q2": {"en.wikipedia": "B"}})  # fmt: skip
    assert counts[0] == {"project": "en.wikipedia", "cancer": 1, "screening": 0, "treatment": 0,
                         "prevention": 0, "drug": 1, "all": 2}  # fmt: skip


def test_cached_sparql_sends_a_query_once(make_client, tmp_path):
    body = {"results": {"bindings": [{"item": {"type": "uri",
            "value": "http://www.wikidata.org/entity/Q1"}}]}}  # fmt: skip
    client, session = make_client(lambda m, u, p, h: FakeResponse(200, body))
    path = tmp_path / "q.json"
    assert topics.cached_sparql(client, "SELECT", path) == [{"item": "Q1"}]
    assert topics.cached_sparql(client, "SELECT", path) == [{"item": "Q1"}]
    assert len(session.calls) == 1
    assert json.loads(path.read_text()) == [{"item": "Q1"}]


def test_build_writes_the_topic_set(make_client, tmp_path):
    def handler(m, u, p, h):
        if u.endswith("/sparql"):
            q = p["query"]
            if "P2176" in q:
                return FakeResponse(200, {"results": {"bindings": [
                    {"drug": {"type": "uri", "value": "http://www.wikidata.org/entity/Q9"},
                     "cancers": {"type": "literal", "value": "3"}}]}})  # fmt: skip
            if "VALUES" in q:
                return FakeResponse(200, {"results": {"bindings": [
                    {"item": {"type": "uri", "value": "http://www.wikidata.org/entity/Q7"},
                     "article": {"type": "uri", "value": "https://fr.wikipedia.org/wiki/Chimioth%C3%A9rapie"},
                     "title": {"type": "literal", "value": "Chimiothérapie"}}]}})  # fmt: skip
            return FakeResponse(200, {"results": {"bindings": [
                {"item": {"type": "uri", "value": "http://www.wikidata.org/entity/Q1"},
                 "icd10": {"type": "literal", "value": "C50"},
                 "article": {"type": "uri", "value": "https://en.wikipedia.org/wiki/Breast_cancer"},
                 "title": {"type": "literal", "value": "Breast cancer"}}]}})  # fmt: skip
        return FakeResponse(200, {"query": {"pages": [
            {"title": "Chemotherapy", "pageid": 7, "pageprops": {"wikibase_item": "Q7"}}]}})  # fmt: skip

    seed = tmp_path / "data/topics/seed.csv"
    seed.parent.mkdir(parents=True)
    seed.write_text("kind,en_title,note\ntreatment,Chemotherapy,\n", encoding="utf-8")
    client, _ = make_client(handler)
    summary = topics.build(client, seed, tmp_path, say=lambda m: None)
    assert summary["topics"] == {"cancer": 1, "treatment": 1}
    got = topics.read_topics(tmp_path / "data/topics/topics.csv")
    assert [(t.qid, t.kind) for t in got] == [("Q1", "cancer"), ("Q7", "treatment")]
    titles = (tmp_path / "data/interim/topics/titles.csv").read_text(encoding="utf-8")
    assert "Q7,fr.wikipedia,Chimiothérapie" in titles
    again = topics.build(client, seed, tmp_path, say=lambda m: None)  # all cached now
    assert again["topics"] == summary["topics"]


def test_records_refuse_unknown_fields_and_need_the_model_for_llm_rows():
    with pytest.raises(ValidationError):
        Topic(qid="Q1", kind="cancer", wikipedias=1, selected_by="icd10_c",
              provenance="rule_selected", colour="red")  # fmt: skip
    with pytest.raises(ValidationError, match="name the model"):
        Topic(qid="Q1", kind="drug", wikipedias=1, selected_by="seed_list",
              provenance="llm_generated_unreviewed")  # fmt: skip
    with pytest.raises(ValidationError, match="names no model"):
        Topic(qid="Q1", kind="drug", wikipedias=1, selected_by="seed_list",
              provenance="human_written", model=MODEL)  # fmt: skip
    with pytest.raises(ValidationError):
        Topic(qid="X1", kind="cancer", wikipedias=1, selected_by="icd10_c",
              provenance="rule_selected")  # fmt: skip
    with pytest.raises(ValidationError, match="rule_selected"):
        Topic(qid="Q1", kind="cancer", wikipedias=1, selected_by="icd10_c",
              provenance="human_written")  # fmt: skip
    with pytest.raises(ValidationError, match="rule_selected"):
        Topic(qid="Q1", kind="drug", wikipedias=1, selected_by="seed_list",
              provenance="rule_selected")  # fmt: skip


def test_calendar_event_rules():
    base = dict(event_id="us-breast-month-2024", kind="awareness_month",
                name="National Breast Cancer Awareness Month, 2024", start=date(2024, 10, 1),
                end=date(2024, 10, 31), country="US", body="President of the United States",
                source_url="https://www.federalregister.gov/d/2024-22986",
                retrieved=date(2026, 12, 4), provenance="human_written", topics=("Q128581",))  # fmt: skip
    assert CalendarEvent(**base).country == "US"
    with pytest.raises(ValidationError, match="end before it starts"):
        CalendarEvent(**{**base, "end": date(2024, 9, 1)})
    with pytest.raises(ValidationError, match="Wikidata ids"):
        CalendarEvent(**{**base, "topics": ("breast cancer",)})


def test_public_figure_rows_only_for_self_disclosed_adults():
    base = dict(person_qid="Q1", cancer_as_stated="breast cancer", made_public=date(2020, 1, 1),
                article_url="https://en.wikipedia.org/w/index.php?title=X&oldid=123",
                citation_url="https://example.org/a", self_disclosed=True,
                adult_when_made_public=True, provenance="human_written")  # fmt: skip
    assert PublicFigureDiagnosis(**base).person_qid == "Q1"
    with pytest.raises(ValidationError, match="themselves"):
        PublicFigureDiagnosis(**{**base, "self_disclosed": False})
    with pytest.raises(ValidationError, match="no minors"):
        PublicFigureDiagnosis(**{**base, "adult_when_made_public": False})
    with pytest.raises(ValidationError):
        PublicFigureDiagnosis(**{**base, "article_url": "https://en.wikipedia.org/wiki/X"})


def test_topic_set_v1_labels_rule_rows_and_keeps_the_set():
    from collections import Counter
    from pathlib import Path

    rows = topics.read_topics(Path(__file__).parents[1] / "data" / "topics" / "v1" / "topics.csv")
    assert len(rows) == 398 and len({t.qid for t in rows}) == 398
    assert Counter(t.provenance for t in rows) == {
        "rule_selected": 359, "llm_drafted_human_validated": 39,
    }  # fmt: skip
    assert all((t.selected_by != "seed_list") == (t.provenance == "rule_selected") for t in rows)
