from __future__ import annotations

import json
from datetime import date

import pytest

from cancerpulse import calendar_build as cb
from cancerpulse.events import proclaimed_month
from cancerpulse.models import Topic

TOPICS = [
    Topic(qid="Q12078", kind="cancer", label_en="cancer", en_title="Cancer", wikipedias=1,
          selected_by="icd10_c", provenance="rule_selected"),
    Topic(qid="Q128581", kind="cancer", label_en="breast cancer", en_title="Breast cancer",
          wikipedias=1, selected_by="icd10_c", provenance="rule_selected"),
    Topic(qid="Q5", kind="screening", label_en="x", en_title="Breast cancer screening",
          wikipedias=1, selected_by="seed_list", provenance="llm_drafted_human_validated",
          model="m"),
    Topic(qid="Q7", kind="cancer", label_en="neuroendocrine tumor",
          en_title="Neuroendocrine tumor", wikipedias=1, selected_by="icd10_c",
          provenance="rule_selected"),
]  # fmt: skip
NAMES = cb.topic_names(TOPICS)


@pytest.mark.parametrize(
    ("text", "qids"),
    [
        ("National Breast Cancer Awareness Month, 2016", ("Q128581",)),
        ("Breast Cancer: Screening", ("Q5", "Q128581")),
        ("Cancer Control Month, 2017", ("Q12078",)),
        ("FDA approved X for neuroendocrine tumors of the pancreas", ("Q7",)),
        ("FDA approved Y for hemophilia A", ()),
    ],
)
def test_link_topics(text, qids):
    assert cb.link_topics(text, NAMES) == qids


def test_proclaimed_month_skips_page_markers():
    text = "do hereby proclaim September 2015 [[Page 53454]] as National Prostate Cancer"
    assert proclaimed_month(text) == (2015, 9)


def test_original_url():
    assert cb.original_url("/7993/20201219232235/https://www.fda.gov/drugs/x") == (
        "https://www.fda.gov/drugs/x"
    )
    assert cb.original_url("/web/2017/http://www.fda.gov/Drugs/a.htm") == (
        "https://www.fda.gov/Drugs/a.htm"
    )
    assert cb.original_url("/drugs/y") == "https://www.fda.gov/drugs/y"


def test_fda_table_and_list():
    table = (
        '<table><tr><th>a</th></tr><tr><td><a href="/drugs/fda-approves-z">FDA approves z for '
        "breast cancer</a></td><td>x</td><td>3/4/2024</td></tr></table>"
    )
    assert cb.fda_table(table) == [{"name": "FDA approves z for breast cancer",
                                    "text": "FDA approves z for breast cancer",
                                    "date": "2024-03-04", "url": "https://www.fda.gov/drugs/fda-approves-z"}]  # fmt: skip
    items = (
        "<ul><li>FDA approved q (QQ, Maker Inc.) for breast cancer. "
        '<a href="/web/1/http://www.fda.gov/q.htm">More Information</a>. December 19, 2016</li>'
        "<li>FDA warns about something. January 2, 2016</li></ul>"
    )
    rows = cb.fda_list(items)
    assert rows == [{"name": "FDA approved q (QQ, Maker Inc.)",
                     "text": "FDA approved q (QQ, Maker Inc.) for breast cancer.",
                     "date": "2016-12-19", "url": "https://www.fda.gov/q.htm"}]  # fmt: skip


def test_uspstf_final_reads_any_type():
    page = "<p>Final Recommendation Statement Breast Cancer: Medication Use to Reduce Risk September 03, 2019</p>"
    assert cb.uspstf_final(page) == (
        "Breast Cancer: Medication Use to Reduce Risk",
        date(2019, 9, 3),
    )
    assert cb.uspstf_final("<p>nothing</p>") is None


def test_build_from_saved_pages(tmp_path, monkeypatch):
    pages = tmp_path
    fr = {"count": 3, "results": [
        {"title": "National Breast Cancer Awareness Month, 2016", "document_number": "2016-1",
         "publication_date": "2016-10-06", "signing_date": "2016-09-30"},
        {"title": "50th Anniversary of the National Cancer Act", "document_number": "2021-1",
         "publication_date": "2021-12-28", "signing_date": "2021-12-23"},
        {"title": "National Farm Safety Week", "document_number": "2016-2",
         "publication_date": "2016-09-20", "signing_date": "2016-09-16"},
    ]}  # fmt: skip
    (pages / "fr.json").write_text(json.dumps(fr))
    (pages / "govinfo_2016-1.htm").write_text("<p>do hereby proclaim October 2016 as National</p>")
    monkeypatch.setattr(cb, "USPSTF_TOPICS", ("breast-cancer-screening", "oral-cancer-screening"))
    monkeypatch.setattr(cb, "USPSTF_ARCHIVED", ("breast-cancer-screening-january-2016",))
    (pages / "uspstf_breast.html").write_text(
        "Final Recommendation Statement Breast Cancer: Screening April 30, 2024"
    )
    (pages / "uspstf_oral-cancer-screening.html").write_text(
        "Final Recommendation Statement Oral Cancer: Screening November 15, 2013"
    )
    (pages / "uspstf_archived_breast-cancer-screening-january-2016.html").write_text(
        "Final Recommendation Statement Breast Cancer: Screening January 11, 2016"
    )
    table = ('<tr><td><a href="/drugs/fda-approves-z">FDA approves z for breast cancer</a></td>'
             "<td>3/4/2024</td></tr>")  # fmt: skip
    monkeypatch.setattr(cb, "FDA_PAGES", (("now.html", None, "table"),
                                          ("old.html", "https://web.archive.org/x", "table")))  # fmt: skip
    (pages / "now.html").write_text(table)
    (pages / "old.html").write_text(table)
    events, notes = cb.build(pages, date(2026, 12, 4), TOPICS, date(2026, 12, 3), fr_file="fr.json")
    assert [e.kind for e in events] == ["guideline", "awareness_month", "approval", "guideline"]
    month = events[1]
    assert (month.start, month.end) == (date(2016, 10, 1), date(2016, 10, 31))
    assert month.source_url == "https://www.govinfo.gov/content/pkg/FR-2016-10-06/html/2016-1.htm"
    assert month.topics == ("Q128581",) and month.provenance == "human_written"
    assert notes["proclamations"]["not_months"] == ["50th Anniversary of the National Cancer Act"]
    assert notes["uspstf"]["outside_span"] == ["Oral Cancer: Screening (2013-11-15)"]
    assert notes["fda"] == {"by_page": {"now.html": 1}, "duplicates_across_pages": 1}
    assert events[2].read_from is None
