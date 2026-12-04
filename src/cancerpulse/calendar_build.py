"""The calendar for the whole span: dates, names and links, each with its source.

Three US sources, each read by code from saved pages (``data/interim/pages/``):

- **Awareness months:** presidential proclamations with "Cancer" in the title, listed by the
  Federal Register's API; the month comes from the proclamation's own text on GovInfo.
- **USPSTF final recommendations on cancer:** each topic's page gives the date of its final
  recommendation statement, and links its earlier versions; versions inside the span are read
  from their own archived pages on the Task Force's site.
- **FDA oncology approval notices:** FDA's notification page, read today, and, for the years it
  no longer lists, earlier copies of FDA's own pages: a Wayback Machine capture that FDA's page
  links for 2006 to 2016, FDA's own Archive-It capture for 2017 to 2020, and a Wayback Machine
  capture of the current page (January 2023) for 2020 to 2023. Such events carry the copy's
  address in ``read_from``; ``source_url`` is FDA's own address for the notice.

Each event is linked to the topics whose English name (or its plural) appears in the source's
name for it (or, for an FDA notice, in its notice), by :func:`link_topics`, after lower-casing
and replacing punctuation with spaces; general topics (cancer, neoplasm, carcinoma, metastasis)
are linked only when nothing more specific is named. FDA's former hematology/oncology page also
listed approvals for blood disorders that are not cancers; they are kept as FDA listed them and
are often linked to no topic.
"""

from __future__ import annotations

import html
import json
import re
from collections import Counter
from collections.abc import Iterable
from datetime import date, datetime
from pathlib import Path
from typing import Any

from cancerpulse.events import (
    FDA_BODY,
    FR_BODY,
    MONTHS,
    USPSTF_BODY,
    _text,
    event_id,
    month_end,
    proclaimed_month,
)
from cancerpulse.models import CalendarEvent, Topic

SPAN_START = date(2015, 7, 1)
USPSTF_SITE = "https://www.uspreventiveservicestaskforce.org"
GOVINFO = "https://www.govinfo.gov/content/pkg/FR-{pub}/html/{number}.htm"
GENERAL_NAMES = frozenset({"cancer", "neoplasm", "carcinoma", "metastasis", "tumor", "tumour"})
MONTH_RE = "|".join(MONTHS)

#: USPSTF topic pages read: the slug and whether the topic concerns cancer.
USPSTF_TOPICS = (
    "breast-cancer-screening", "colorectal-cancer-screening", "lung-cancer-screening",
    "cervical-cancer-screening", "prostate-cancer-screening", "skin-cancer-screening",
    "breast-cancer-medications-for-risk-reduction",
    "brca-related-cancer-risk-assessment-genetic-counseling-and-genetic-testing",
    "ovarian-cancer-screening", "skin-cancer-counseling", "pancreatic-cancer-screening",
    "thyroid-cancer-screening",
    "vitamin-supplementation-to-prevent-cvd-and-cancer-preventive-medication",
    "bladder-cancer-in-adults-screening", "oral-cancer-screening", "testicular-cancer-screening",
)  # fmt: skip
#: Earlier versions inside the span, read from their archived pages on the Task Force's site.
USPSTF_ARCHIVED = (
    "breast-cancer-screening-january-2016", "colorectal-cancer-screening-june-2016",
    "skin-cancer-screening-july-2016",
    "aspirin-to-prevent-cardiovascular-disease-and-cancer-april-2016",
)  # fmt: skip

FDA_PAGES = (
    # (saved file, the copy's address or None for FDA's own page read today, layout)
    ("fda_onc.html", None, "table"),
    ("fda_wayback_onc_20230121.html",
     "https://web.archive.org/web/20230121192100/https://www.fda.gov/drugs/"
     "resources-information-approved-drugs/oncology-cancer-hematologic-malignancies-approval-"
     "notifications", "table"),
    ("fda_archive_2017_2022.html",
     "https://wayback.archive-it.org/7993/20201219232235/https://www.fda.gov/drugs/"
     "resources-information-approved-drugs/hematologyoncology-cancer-approvals-safety-"
     "notifications", "list"),
    ("fda_archive_2006_2016.html",
     "https://web.archive.org/web/20170111064250/http://www.fda.gov/Drugs/InformationOnDrugs/"
     "ApprovedDrugs/ucm279174.htm", "list"),
)  # fmt: skip
APPROVAL_RE = re.compile(
    r"^(?:the\s+)?(?:U\.S\.\s+)?(?:FDA|Food and Drug Administration)\s+"
    r"(?:granted|grants|approved|approves|expanded|expands)\b",
    re.I,
)


def _norm(text: str) -> str:
    text = html.unescape(text).lower()
    text = re.sub(r"\s*\((?:oncology|medicine|disease|cancer)\)", "", text)
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def topic_names(topics: Iterable[Topic]) -> list[tuple[str, str]]:
    """``(name, qid)`` for matching: each topic's English title and label, normalised."""
    out = set()
    for t in topics:
        for name in (t.en_title, t.label_en):
            if not name:
                continue
            n = _norm(name)
            if len(n) >= 5 or n in GENERAL_NAMES:
                out.add((n, t.qid))
    return sorted(out, key=lambda x: (-len(x[0]), x))


def link_topics(text: str, names: list[tuple[str, str]]) -> tuple[str, ...]:
    """The topics named in ``text``: general ones only when nothing more specific is named."""
    hay = f" {_norm(text)} "
    found = {qid for name, qid in names if f" {name} " in hay or f" {name}s " in hay}
    general = {qid for name, qid in names if name in GENERAL_NAMES}
    specific = found - general
    chosen = specific or found
    return tuple(sorted(chosen, key=lambda q: int(q[1:])))


# --- awareness months --------------------------------------------------------------------


def proclamation_events(
    pages: Path, retrieved: date, names: list[tuple[str, str]], fr_file: str
) -> tuple[list[CalendarEvent], dict[str, Any]]:
    data = json.loads((pages / fr_file).read_text(encoding="utf-8"))
    out, skipped = [], []
    for doc in data["results"]:
        title = doc["title"]
        if "cancer" not in title.lower():
            continue
        if not re.search(r"\bMonth\b", title):
            skipped.append(title)
            continue
        number, published = doc["document_number"], doc["publication_date"]
        text_path = pages / f"govinfo_{number}.htm"
        month = proclaimed_month(_text(text_path.read_text(encoding="utf-8")))
        if month is None:
            raise ValueError(f"no proclaimed month in {text_path.name}")
        year, mon = month
        start = date(year, mon, 1)
        if start < SPAN_START.replace(day=1):
            continue
        out.append(
            CalendarEvent(
                event_id=event_id("awareness_month", title, start), kind="awareness_month",
                name=title, start=start, end=month_end(year, mon), country="US", body=FR_BODY,
                source_url=GOVINFO.format(pub=published, number=number),
                source_date=date.fromisoformat(doc["signing_date"]), retrieved=retrieved,
                topics=link_topics(title, names), provenance="human_written",
            )
        )  # fmt: skip
    return out, {"matched_cancer_in_text": data.get("count"), "not_months": skipped}


# --- USPSTF ------------------------------------------------------------------------------


def uspstf_final(page: str) -> tuple[str, date] | None:
    """The topic's name and the date of its final recommendation statement (any type)."""
    text = _text(re.sub(r"(?s)<script.*?</script>|<style.*?</style>", "", page))
    m = re.search(
        r"Final Recommendation Statement (.{5,160}?) (" + MONTH_RE + r") (\d{1,2}), (\d{4})", text
    )
    if not m:
        return None
    when = datetime.strptime(f"{m.group(2)} {m.group(3)} {m.group(4)}", "%B %d %Y").date()
    return m.group(1), when


def uspstf_file(pages: Path, slug: str, archived: bool = False) -> Path:
    if archived:
        return pages / f"uspstf_archived_{slug}.html"
    if slug == "breast-cancer-screening":
        return pages / "uspstf_breast.html"
    return pages / f"uspstf_{slug}.html"


def uspstf_events(
    pages: Path, retrieved: date, names: list[tuple[str, str]], end: date
) -> tuple[list[CalendarEvent], dict[str, Any]]:
    out, outside = [], []
    for slug, archived in [(s, False) for s in USPSTF_TOPICS] + [
        (s, True) for s in USPSTF_ARCHIVED
    ]:
        found = uspstf_final(uspstf_file(pages, slug, archived).read_text(encoding="utf-8"))
        if found is None:
            raise ValueError(f"no final statement date for {slug}")
        name, when = found
        if not SPAN_START <= when <= end:
            outside.append(f"{name} ({when})")
            continue
        out.append(
            CalendarEvent(
                event_id=event_id("guideline", name, when), kind="guideline", name=name,
                start=when, country="US", body=USPSTF_BODY,
                source_url=f"{USPSTF_SITE}/uspstf/recommendation/{slug}", source_date=when,
                retrieved=retrieved, topics=link_topics(name, names), provenance="human_written",
            )
        )  # fmt: skip
    return out, {"outside_span": outside}


# --- FDA ---------------------------------------------------------------------------------


def original_url(href: str) -> str:
    """FDA's own address for a link on FDA's page or on an archived copy of it."""
    href = html.unescape(href)
    m = re.search(r"(https?://www\.fda\.gov/.*)$", href)
    if m:
        return m.group(1).replace("http://", "https://", 1)
    if href.startswith("/"):
        return "https://www.fda.gov" + href
    return href


def fda_table(page: str) -> list[dict[str, str]]:
    """Rows of the notification table: name, link, date (as FDA's table gives them)."""
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        if len(cells) < 2:
            continue
        link = re.search(r'href="([^"]+)"[^>]*>(.*?)</a>', cells[0], re.S)
        when = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", _text(cells[-1]))
        if not link or not when:
            continue
        m, d, y = (int(x) for x in when.groups())
        name = _text(link.group(2))
        out.append({"name": name, "text": name, "date": date(y, m, d).isoformat(),
                    "url": original_url(link.group(1))})  # fmt: skip
    return out


def fda_list(page: str) -> list[dict[str, str]]:
    """Items of FDA's older list layout: a sentence, a link, and the date at the end."""
    out = []
    body = re.sub(r"(?s)<script.*?</script>|<style.*?</style>|<head.*?</head>", "", page)
    for item in re.findall(r"(?s)<li[^>]*>(.*?)</li>", body):
        text = _text(item)
        if not APPROVAL_RE.search(text):
            continue
        when = re.search(r"(" + MONTH_RE + r") (\d{1,2}), (\d{4})\s*$", text)
        link = re.search(r'href="([^"]+)"', item)
        if not when or not link:
            continue
        day = datetime.strptime(" ".join(when.groups()), "%B %d %Y").date()
        sentence = re.sub(r"\s*More [Ii]nformation\s*\.?.*$", "", text).strip()
        m = re.match(r"^(.*?\([^)]*\))", sentence)
        name = m.group(1) if m and len(m.group(1)) <= 200 else sentence.split(" for ")[0]
        out.append({"name": name.strip()[:200], "text": sentence, "date": day.isoformat(),
                    "url": original_url(link.group(1))})  # fmt: skip
    return out


def fda_events(
    pages: Path, retrieved: date, names: list[tuple[str, str]], end: date
) -> tuple[list[CalendarEvent], dict[str, Any]]:
    seen: dict[tuple[str, str], CalendarEvent] = {}
    per_source: Counter[str] = Counter()
    duplicates = 0
    for fname, copy_url, layout in FDA_PAGES:
        page = (pages / fname).read_text(encoding="utf-8", errors="replace")
        rows = fda_table(page) if layout == "table" else fda_list(page)
        for r in rows:
            when = date.fromisoformat(r["date"])
            if not SPAN_START <= when <= end:
                continue
            key = (r["date"], r["url"].rstrip("/").rsplit("/", 1)[-1])
            if key in seen:
                duplicates += 1
                continue
            seen[key] = CalendarEvent(
                event_id=event_id("approval", r["name"], when), kind="approval",
                name=r["name"], start=when, country="US", body=FDA_BODY, source_url=r["url"],
                source_date=when, retrieved=retrieved, topics=link_topics(r["text"], names),
                read_from=copy_url, provenance="human_written",
            )  # fmt: skip
            per_source[fname] += 1
    return list(seen.values()), {"by_page": dict(per_source), "duplicates_across_pages": duplicates}


def build(
    pages: Path,
    retrieved: date,
    topics: list[Topic],
    end: date,
    fr_file: str = "fr_proclamations_cancer_2015on.json",
) -> tuple[list[CalendarEvent], dict[str, Any]]:
    """Every event in the span, sorted, with notes for the report (counts and gaps)."""
    names = topic_names(t for t in topics if t.kind != "drug")
    months, m_notes = proclamation_events(pages, retrieved, names, fr_file)
    guides, g_notes = uspstf_events(pages, retrieved, names, end)
    approvals, f_notes = fda_events(pages, retrieved, names, end)
    events = sorted(months + guides + approvals, key=lambda e: (e.start, e.event_id))
    ids = Counter(e.event_id for e in events)
    clashes = [i for i, n in ids.items() if n > 1]
    if clashes:
        fixed, used = [], Counter()
        for e in events:
            if ids[e.event_id] > 1:
                used[e.event_id] += 1
                e = e.model_copy(update={"event_id": f"{e.event_id}-{used[e.event_id]}"})
            fixed.append(e)
        events = fixed
    by_kind_year: Counter[str] = Counter(f"{e.kind}:{e.start.year}" for e in events)
    notes = {
        "events": len(events),
        "by_kind": dict(Counter(e.kind for e in events)),
        "by_kind_year": dict(sorted(by_kind_year.items())),
        "without_topic": sum(1 for e in events if not e.topics),
        "id_clashes_numbered": len(clashes),
        "proclamations": m_notes,
        "uspstf": g_notes,
        "fda": f_notes,
    }
    return events, notes
