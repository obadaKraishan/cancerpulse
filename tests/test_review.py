from __future__ import annotations

import json

import pytest

from cancerpulse import review
from cancerpulse.models import Topic
from cancerpulse.topics import SEED_MODEL
from tests.conftest import FakeResponse

ITEMS = {
    "Q48360": {"label": "hippocampus", "titles": {"en.wikipedia": "Hippocampus"},
               "icd10": set(), "icd10cm": {"C71.2"}, "icd11": set()},
    "Q2643555": {"label": "Gardasil", "titles": {"en.wikipedia": "Gardasil", "de.wikipedia": "G"},
                 "icd10": set(), "icd10cm": {"C53"}, "icd11": set()},
}  # fmt: skip


def topic(qid, kind="cancer", seed=False, **kw):
    return Topic(
        qid=qid, kind=kind, label_en=kw.pop("label", qid), en_title=kw.pop("title", qid),
        wikipedias=kw.pop("wikipedias", 2),
        selected_by="seed_list" if seed else "icd10_c",
        provenance="llm_generated_unreviewed" if seed else "rule_selected",
        model=SEED_MODEL if seed else None, **kw,
    )  # fmt: skip


@pytest.fixture
def build():
    topics = [
        topic("Q10"),
        topic("Q38057954", label="Adie-Critchley syndrome"),
        topic("Q11", "screening", seed=True),
        topic("Q12", "treatment", seed=True),
        topic("Q13", "drug", seed=True),
    ]
    titles = {t.qid: {"en.wikipedia": f"T{t.qid}", "fr.wikipedia": f"F{t.qid}"} for t in topics}
    exclusions = [
        {"qid": "Q48360", "label_en": "hippocampus", "reason": "a part of the brain",
         "provenance": "llm_generated_unreviewed", "model": SEED_MODEL},
        {"qid": "Q2643555", "label_en": "Gardasil", "reason": "a vaccine",
         "provenance": "llm_generated_unreviewed", "model": SEED_MODEL},
    ]  # fmt: skip
    prevention = [topic("Q900189", "prevention", seed=True)]
    prevention_titles = {"Q900189": {"en.wikipedia": "HPV vaccine"}}
    return topics, titles, exclusions, prevention, prevention_titles


def answers_for(rows, **by_qid):
    out = []
    for r in rows:
        a = {k: str(v) for k, v in r.items()}
        answer, _, edit = by_qid.get(r["qid"], a["answer"] or "keep").partition(":")
        a["answer"], a["edit_to"] = answer, edit
        out.append(a)
    return out


def test_sheet_rows_cover_every_section(build):
    topics, _titles, exclusions, prevention, _ = build
    rows = review.sheet_rows(topics, exclusions, prevention, ITEMS)
    sections = [r["section"] for r in rows]
    assert sections == ["seed", "seed", "seed", "exclusion", "exclusion", "doubtful", "prevention"]
    drug = next(r for r in rows if r["kind"] == "drug")
    assert drug["answer"] == "later"
    assert rows[3]["english_article"] == "https://en.wikipedia.org/wiki/Hippocampus"
    assert all(r["wikidata"].startswith("https://www.wikidata.org/wiki/Q") for r in rows)


def test_sheet_round_trip(tmp_path, build):
    topics, _titles, exclusions, prevention, _ = build
    rows = review.sheet_rows(topics, exclusions, prevention, ITEMS)
    path = tmp_path / "r.xlsx"
    review.write_sheet(path, rows)
    back = review.read_answers(path)
    assert [b["qid"] for b in back] == [r["qid"] for r in rows]
    assert back[2]["answer"] == "later"
    assert back[0]["wikipedias"] == "2"


def test_freeze_applies_keep_drop_and_edit(build):
    topics, titles, exclusions, prevention, ptitles = build
    rows = review.sheet_rows(topics, exclusions, prevention, ITEMS)
    answers = answers_for(
        rows, Q11="keep", Q12="edit:kind=prevention", Q48360="keep",
        Q2643555="edit:kind=prevention", Q38057954="drop", Q900189="keep",
    )  # fmt: skip
    frozen = review.freeze(answers, topics, titles, exclusions, prevention, ptitles, ITEMS)
    by = {t.qid: t for t in frozen.topics}
    assert set(by) == {"Q10", "Q11", "Q12", "Q900189", "Q2643555"}
    assert by["Q10"].provenance == "rule_selected"
    assert by["Q11"].provenance == "llm_drafted_human_validated"
    assert (by["Q12"].kind, by["Q12"].provenance) == ("prevention", "llm_drafted_human_edited")
    assert by["Q2643555"].kind == "prevention" and by["Q2643555"].icd10cm == ()
    assert by["Q2643555"].selected_by == "seed_list"
    assert by["Q900189"].provenance == "llm_drafted_human_validated"
    assert frozen.titles["Q2643555"] == {"en.wikipedia": "Gardasil", "de.wikipedia": "G"}
    out = {e["qid"]: e for e in frozen.exclusions}
    assert out["Q48360"]["provenance"] == "llm_drafted_human_validated"
    assert "in v1 as prevention" in out["Q2643555"]["reason"]
    assert out["Q38057954"]["provenance"] == "human_written"
    assert frozen.counts["topics"] == {"cancer": 1, "prevention": 3, "screening": 1}
    assert frozen.counts["series"] == 2 + 2 + 2 + 1 + 2
    assert frozen.counts["answers"]["seed:later"] == 1


def test_dropped_exclusion_comes_back_as_a_cancer(build):
    topics, titles, exclusions, prevention, ptitles = build
    rows = review.sheet_rows(topics, exclusions, prevention, ITEMS)
    answers = answers_for(rows, Q48360="drop")
    frozen = review.freeze(answers, topics, titles, exclusions, prevention, ptitles, ITEMS)
    hippo = next(t for t in frozen.topics if t.qid == "Q48360")
    assert (hippo.kind, hippo.selected_by, hippo.icd10cm) == ("cancer", "icd10cm_c", ("C71.2",))
    assert "Q48360" not in {e["qid"] for e in frozen.exclusions}


def test_freeze_with_a_new_title(build):
    topics, titles, exclusions, prevention, ptitles = build
    rows = review.sheet_rows(topics, exclusions, prevention, ITEMS)
    answers = answers_for(rows, Q11="edit:title=Better title")
    new = topic("Q99", "treatment", seed=True)
    with pytest.raises(review.ReviewError, match="not looked up"):
        review.freeze(answers, topics, titles, exclusions, prevention, ptitles, ITEMS)
    frozen = review.freeze(
        answers, topics, titles, exclusions, prevention, ptitles, ITEMS,
        {"Q11": (new, {"en.wikipedia": "Better title"})},
    )  # fmt: skip
    q99 = next(t for t in frozen.topics if t.qid == "Q99")
    assert (q99.kind, q99.provenance) == ("screening", "llm_drafted_human_edited")
    assert "Q11" not in {t.qid for t in frozen.topics}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"Q11": ""}, "no answer yet"),
        ({"Q11": "maybe"}, "keep, drop, edit or later"),
        ({"Q11": "later"}, "only for the named drugs"),
    ],
)
def test_bad_answers_stop(build, change, message):
    topics, titles, exclusions, prevention, ptitles = build
    rows = review.sheet_rows(topics, exclusions, prevention, ITEMS)
    answers = answers_for(rows)
    for a in answers:
        if a["qid"] in change:
            a["answer"] = change[a["qid"]]
    with pytest.raises(review.ReviewError, match=message):
        review.freeze(answers, topics, titles, exclusions, prevention, ptitles, ITEMS)


@pytest.mark.parametrize("text", ["", "kind=drug", "colour=blue", "title="])
def test_parse_edit_refuses_what_it_cannot_read(text):
    with pytest.raises(review.ReviewError):
        review.parse_edit(text)


def test_parse_edit_reads_kind_and_title():
    e = review.parse_edit("kind=prevention; title=HPV vaccine")
    assert (e.kind, e.title) == ("prevention", "HPV vaccine")


def test_write_frozen_and_core(tmp_path, build):
    topics, titles, exclusions, prevention, ptitles = build
    rows = review.sheet_rows(topics, exclusions, prevention, ITEMS)
    frozen = review.freeze(answers_for(rows), topics, titles, exclusions, prevention, ptitles,
                           ITEMS)  # fmt: skip
    langs = tmp_path / "languages.csv"
    langs.write_text("project,all\nen.wikipedia,150\nfr.wikipedia,99\n")
    core = review.core_projects(langs)
    assert core == ["en.wikipedia"]
    review.write_frozen(tmp_path / "v1", frozen, core)
    series = review.read_series(tmp_path / "v1" / "series.csv")
    assert {s["core"] for s in series if s["project"] == "en.wikipedia"} == {"1"}
    assert {s["core"] for s in series if s["project"] == "fr.wikipedia"} == {"0"}
    counts = json.loads((tmp_path / "v1" / "review_counts.json").read_text())
    assert counts["core_wikipedias"] == ["en.wikipedia"]
    head = (tmp_path / "v1" / "topics.csv").read_text().splitlines()[0]
    assert "few_wikipedias" in head


def test_prevention_candidates_resolve_and_query_once(make_client, tmp_path):
    def handler(method, url, params, headers):
        if "api.php" in url:
            titles = params["titles"].split("|")
            pages = [{"title": t, "pageid": i + 1, "pageprops": {"wikibase_item": f"Q{i + 7}"}}
                     for i, t in enumerate(titles)]  # fmt: skip
            return FakeResponse(200, {"query": {"pages": pages}})
        binding = [
            {"item": {"type": "uri", "value": "http://www.wikidata.org/entity/Q7"},
             "label": {"value": "HPV vaccine"},
             "article": {"value": "https://de.wikipedia.org/wiki/HPV-Impfstoff"},
             "title": {"value": "HPV-Impfstoff"}},
        ]  # fmt: skip
        return FakeResponse(200, {"results": {"bindings": binding}})

    client, session = make_client(handler)
    topics, titles, unresolved = review.prevention_candidates(client, tmp_path)
    assert [t.qid for t in topics] == ["Q7", "Q8"]
    assert titles["Q7"] == {"de.wikipedia": "HPV-Impfstoff"}
    assert topics[0].wikipedias == 1 and unresolved == []
    n = len(session.calls)
    review.prevention_candidates(client, tmp_path)
    assert len(session.calls) == n
