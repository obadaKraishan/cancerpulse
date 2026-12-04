"""Calendar events read from the primary pages of the bodies that set them.

Only dates, names and links are kept, never the pages' text beyond names:

- **Awareness months** (United States) from presidential proclamations, through the Federal
  Register's API: the proclamation's title, its signing date, its link, and the month it
  proclaims (read from the proclamation's own text);
- **Screening recommendations** from the USPSTF's recommendation pages: the topic's name, the
  date of the final recommendation statement and the link;
- **Drug approvals** from FDA's oncology approval notifications: the notice's title (its name),
  its date and its link.

Parsers work on saved answers, so the same pages give the same events.
"""

from __future__ import annotations

import csv
import html
import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any

from cancerpulse.models import CalendarEvent

FDA_BASE = "https://www.fda.gov"
MONTHS = {m: i for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July", "August", "September",
     "October", "November", "December"], start=1)}  # fmt: skip
PROCLAIM_RE = re.compile(
    r"proclaim\s+(?:the\s+month\s+of\s+)?(" + "|".join(MONTHS) + r"),?\s+(\d{4}),?\s+as\s+",
    re.IGNORECASE,
)
EVENT_FIELDS = [
    "event_id", "kind", "name", "start", "end", "country", "body", "source_url", "source_date",
    "retrieved", "topics", "read_from", "provenance", "model",
]  # fmt: skip


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60]


def month_end(year: int, month: int) -> date:
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    return date.fromordinal(nxt.toordinal() - 1)


def proclaimed_month(text: str) -> tuple[int, int] | None:
    """``(year, month)`` from a proclamation's "do hereby proclaim October 2024 as …".

    GovInfo's text carries the printed page's number where a page breaks (``[[Page 53454]]``),
    sometimes inside that phrase; such markers are skipped.
    """
    text = re.sub(r"\s+", " ", re.sub(r"\[\[Page \d+\]\]", " ", text))
    match = PROCLAIM_RE.search(text)
    if not match:
        return None
    return int(match.group(2)), MONTHS[match.group(1).capitalize()]


def fda_notices(page: str) -> list[dict[str, str]]:
    """Rows of FDA's notification table: title, link and date (as the table gives them)."""
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        if len(cells) < 3:
            continue
        link = re.search(r'href="([^"]+)"[^>]*>(.*?)</a>', cells[0], re.S)
        if not link:
            continue
        when = datetime.strptime(_text(cells[-1]), "%m/%d/%Y").date()
        href = link.group(1)
        out.append(
            {"name": _text(link.group(2)), "date": when.isoformat(),
             "url": href if href.startswith("http") else FDA_BASE + href}
        )  # fmt: skip
    return out


def uspstf_final(page: str) -> tuple[str, date] | None:
    """The topic's name and the date of its final recommendation statement."""
    text = _text(re.sub(r"(?s)<script.*?</script>|<style.*?</style>", "", page))
    match = re.search(r"Final Recommendation Statement (.+?): Screening (\w+ \d{2}, \d{4})", text)
    if not match:
        return None
    return f"{match.group(1)}: Screening", datetime.strptime(match.group(2), "%B %d, %Y").date()


def write_events(path: Path | str, events: list[CalendarEvent]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=EVENT_FIELDS)
        writer.writeheader()
        for e in events:
            row: dict[str, Any] = e.model_dump()
            row["topics"] = "|".join(e.topics)
            writer.writerow({k: "" if row[k] is None else row[k] for k in EVENT_FIELDS})


def read_events(path: Path | str) -> list[CalendarEvent]:
    with Path(path).open(newline="", encoding="utf-8") as fh:
        return [
            CalendarEvent(
                **{k: (v or None) for k, v in r.items() if k != "topics"},
                topics=tuple(t for t in r["topics"].split("|") if t),
            )
            for r in csv.DictReader(fh)
        ]


def event_id(kind: str, name: str, when: date) -> str:
    return f"{kind.replace('_', '-')}-{when.isoformat()}-{_slug(name)}"


MODEL = "claude-opus-5-5 (Anthropic; proprietary)"
FR_BODY = "President of the United States (proclamation, Federal Register)"
USPSTF_BODY = "U.S. Preventive Services Task Force"
FDA_BODY = "U.S. Food and Drug Administration"
USPSTF_URL = "https://www.uspreventiveservicestaskforce.org/uspstf/recommendation/"

#: The sample: which source items, and the topics each concerns (chosen by hand, for review).
SAMPLE_PROCLAMATIONS = {
    "2024-22986": ("Q128581",),
    "2024-25807": ("Q47912",),
    "2024-04818": ("Q188874",),
    "2024-20124": ("Q181257",),
    "2024-20122": ("Q172341",),
    "2024-20121": ("Q5097977",),
    "2024-07188": ("Q12078", "Q3044843"),
    "2025-06158": ("Q12078",),
}
SAMPLE_USPSTF = {
    "breast-cancer-screening": ("Q128581", "Q17011492", "Q324634"),
    "colorectal-cancer-screening": ("Q188874", "Q840387"),
    "lung-cancer-screening": ("Q47912", "Q6704277"),
    "cervical-cancer-screening": ("Q160105", "Q5065348", "Q942976"),
    "prostate-cancer-screening": ("Q181257", "Q7250979", "Q409450"),
    "skin-cancer-screening": ("Q192102", "Q180614"),
}
SAMPLE_FDA = {
    "fda-approves-bezuclastinib-combination-sunitinib": ("Q1495661",),
    "fda-approves-giredestrant-adjuvant-treatment": ("Q128581",),
    "fda-grants-accelerated-approval-neladalkib": ("Q3658562", "Q47912"),
    "fda-approves-durvalumab-enfortumab-vedotin": ("Q504775", "Q19904005"),
    "fda-grants-traditional-approval-pembrolizumab": ("Q13896859", "Q12078"),
    "fda-grants-accelerated-approval-dostarlimab-locally-advanced-rectal": ("Q2739660",),
}


def sample_events(pages: Path, retrieved: date) -> list[CalendarEvent]:
    """The 20-event sample, read from the saved primary pages in ``pages``."""
    out: list[CalendarEvent] = []
    fr = {
        r["document_number"]: r
        for r in json.loads((pages / "fr_proclamations_cancer.json").read_text(encoding="utf-8"))[
            "results"
        ]
    }
    for number, topics in SAMPLE_PROCLAMATIONS.items():
        doc = fr[number]
        text_path = pages / f"govinfo_{number}.htm"
        month = proclaimed_month(_text(text_path.read_text(encoding="utf-8")))
        if month is None:
            raise ValueError(f"no proclaimed month in {text_path.name}")
        year, mon = month
        published = date.fromisoformat(doc["publication_date"])
        out.append(
            CalendarEvent(
                event_id=event_id("awareness_month", doc["title"], date(year, mon, 1)),
                kind="awareness_month", name=doc["title"], start=date(year, mon, 1),
                end=month_end(year, mon), country="US", body=FR_BODY,
                source_url=(
                    f"https://www.govinfo.gov/content/pkg/FR-{published.isoformat()}"
                    f"/html/{number}.htm"
                ),
                source_date=date.fromisoformat(doc["signing_date"]), retrieved=retrieved,
                topics=topics, provenance="llm_generated_unreviewed", model=MODEL,
            )
        )  # fmt: skip
    for slug, topics in SAMPLE_USPSTF.items():
        name_file = "uspstf_breast.html" if slug.startswith("breast") else f"uspstf_{slug}.html"
        found = uspstf_final((pages / name_file).read_text(encoding="utf-8"))
        if found is None:
            raise ValueError(f"no final statement date in {name_file}")
        name, when = found
        out.append(
            CalendarEvent(
                event_id=event_id("guideline", name, when), kind="guideline", name=name,
                start=when, country="US", body=USPSTF_BODY, source_url=USPSTF_URL + slug,
                source_date=when, retrieved=retrieved, topics=topics,
                provenance="llm_generated_unreviewed", model=MODEL,
            )
        )  # fmt: skip
    notices = fda_notices((pages / "fda_onc.html").read_text(encoding="utf-8"))
    for prefix, topics in SAMPLE_FDA.items():
        notice = next(n for n in notices if n["url"].rsplit("/", 1)[-1].startswith(prefix))
        when = date.fromisoformat(notice["date"])
        out.append(
            CalendarEvent(
                event_id=event_id("approval", notice["name"], when), kind="approval",
                name=notice["name"], start=when, country="US", body=FDA_BODY,
                source_url=notice["url"], source_date=when, retrieved=retrieved,
                topics=topics, provenance="llm_generated_unreviewed", model=MODEL,
            )
        )  # fmt: skip
    return sorted(out, key=lambda e: (e.start, e.event_id))
