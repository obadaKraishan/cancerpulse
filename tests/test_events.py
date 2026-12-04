"""Calendar parsers on small copies of the pages' structure. No network."""

from __future__ import annotations

from datetime import date

from cancerpulse import events
from cancerpulse.models import CalendarEvent

FDA = """<table><tr><th>Webpage</th><th>Description</th><th>Date</th></tr>
<tr><td><a href="/drugs/cancer-approvals/fda-approves-x-for-y">FDA approves x for y &amp; z</a></td>
<td>On December 3, 2026, the Food and Drug Administration approved x.</td><td>12/3/2026</td></tr>
<tr><td>no link here</td><td>x</td><td>1/1/2026</td></tr>
<tr><td><a href="https://www.fda.gov/a">FDA grants accelerated approval to w</a></td><td>.</td>
<td>9/9/2025</td></tr></table>"""

USPSTF = """<html><script>var x = "Final Recommendation Statement";</script><body>
Home Recommendation Topics Recommendation: Lung Cancer: Screening
<h1>Final Recommendation Statement</h1> <h2>Lung Cancer: Screening</h2>
<div>March 09, 2021</div> Recommendations made by the USPSTF are independent</body></html>"""


def test_fda_notices_keep_name_date_and_link():
    rows = events.fda_notices(FDA)
    assert rows == [
        {"name": "FDA approves x for y & z", "date": "2026-12-03",
         "url": "https://www.fda.gov/drugs/cancer-approvals/fda-approves-x-for-y"},
        {"name": "FDA grants accelerated approval to w", "date": "2025-09-09",
         "url": "https://www.fda.gov/a"},
    ]  # fmt: skip


def test_uspstf_final_statement_name_and_date():
    assert events.uspstf_final(USPSTF) == ("Lung Cancer: Screening", date(2021, 3, 9))
    assert events.uspstf_final("<html>nothing</html>") is None


def test_proclaimed_month():
    text = "NOW, THEREFORE, I … do hereby proclaim October 2024 as National Breast Cancer"
    assert events.proclaimed_month(text) == (2024, 10)
    text = "do hereby proclaim the month of September, 2023, as National Childhood Cancer"
    assert events.proclaimed_month(text) == (2023, 9)
    assert events.proclaimed_month("no proclamation here") is None
    assert events.month_end(2024, 2) == date(2024, 2, 29)
    assert events.month_end(2024, 12) == date(2024, 12, 31)


def test_events_round_trip(tmp_path):
    e = CalendarEvent(
        event_id=events.event_id("guideline", "Lung Cancer: Screening", date(2021, 3, 9)),
        kind="guideline", name="Lung Cancer: Screening", start=date(2021, 3, 9), country="US",
        body="USPSTF", source_url="https://www.uspreventiveservicestaskforce.org/x",
        source_date=date(2021, 3, 9), retrieved=date(2026, 12, 4), topics=("Q47912",),
        provenance="llm_generated_unreviewed", model="m",
    )  # fmt: skip
    assert e.event_id == "guideline-2021-03-09-lung-cancer-screening"
    events.write_events(tmp_path / "e.csv", [e])
    assert events.read_events(tmp_path / "e.csv") == [e]


def test_sample_events_from_saved_pages(tmp_path):
    import json

    months = ["March", "April", "September", "October", "November"]
    results = []
    for i, number in enumerate(events.SAMPLE_PROCLAMATIONS):
        month = months[i % len(months)]
        results.append(
            {"document_number": number, "title": f"National Example Month {i}, 2024",
             "publication_date": "2024-10-03", "signing_date": "2024-09-30"}
        )  # fmt: skip
        (tmp_path / f"govinfo_{number}.htm").write_text(
            f"<pre>do hereby proclaim {month} 2024 as National Example Month.</pre>",
            encoding="utf-8",
        )
    (tmp_path / "fr_proclamations_cancer.json").write_text(
        json.dumps({"results": results}), encoding="utf-8"
    )
    for slug in events.SAMPLE_USPSTF:
        name = "uspstf_breast.html" if slug.startswith("breast") else f"uspstf_{slug}.html"
        (tmp_path / name).write_text(
            "Final Recommendation Statement Some Cancer: Screening May 08, 2018", encoding="utf-8"
        )
    rows = "".join(
        f'<tr><td><a href="/drugs/cancer-approvals/{p}-x">FDA approves {p}</a></td>'
        f"<td>.</td><td>11/{i + 1}/2026</td></tr>"
        for i, p in enumerate(events.SAMPLE_FDA)
    )
    (tmp_path / "fda_onc.html").write_text(f"<table>{rows}</table>", encoding="utf-8")
    got = events.sample_events(tmp_path, date(2026, 12, 4))
    assert len(got) == 20
    kinds = [e.kind for e in got]
    assert kinds.count("awareness_month") == 8 and kinds.count("guideline") == 6
    month = next(e for e in got if e.kind == "awareness_month")
    assert month.start.day == 1 and month.end.month == month.start.month
    assert month.source_url.startswith("https://www.govinfo.gov/content/pkg/FR-2024-10-03/")
    assert all(e.provenance == "llm_generated_unreviewed" and e.topics for e in got)
