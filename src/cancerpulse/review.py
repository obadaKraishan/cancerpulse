"""The maintainer's review of the topic set, and the frozen set it gives.

1. :func:`prevention_candidates` finds the ``prevention`` topics (vaccines that prevent
   cancers) and their articles: the English Wikipedia's API resolves the titles, and one query
   on the Wikidata Query Service gives the articles in every language. Both answers are cached.
2. :func:`write_sheet` writes a workbook with every row a person must look at: the seed rows
   (drafted by a language model), the exclusion list, the doubtful items the ICD-code rule let
   in, and the prevention rows. Each row has an answer cell (``keep``, ``drop``, ``edit``, or
   ``later`` for the named drugs, which wait for a later release) and a note.
3. :func:`apply` reads the answers and freezes a version of the set in ``data/topics/v<N>/``:
   ``topics.csv`` (one row per item, with provenance), ``series.csv`` (one row per item and
   Wikipedia, with the article's title), ``exclude.csv`` and ``review_counts.json``.

Provenance after the review: rows the maintainer kept become ``llm_drafted_human_validated``;
rows he changed become ``llm_drafted_human_edited``; rows found by the ICD-code rule are
``rule_selected`` (selected by a fixed rule from Wikidata's human-edited items; no language
model chose them).

An edit is written ``kind=<kind>`` (for example ``kind=prevention``) and, or, ``title=<English
title>``; anything else stops :func:`apply` so that it can be handled by hand.
"""

from __future__ import annotations

import csv
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from cancerpulse.client import WikimediaClient
from cancerpulse.models import Topic
from cancerpulse.topics import (
    KINDS,
    SEED_ARTICLES_QUERY,
    SEED_MODEL,
    cached_resolve,
    cached_sparql,
    collect_articles,
    read_exclusions,
    read_topics,
)

PREVENTION_TITLES = ("HPV vaccine", "Hepatitis B vaccine")
#: Items the ICD-code rule let in whose labels do not read as cancers (topics.md section 1).
DOUBTFUL = {
    "Q38057954": "carries ICD-10 C71.1, but its label names a syndrome",
    "Q18975234": "carries ICD-10-CM C46 and C83, but its label names an infection",
}
SECTIONS = ("seed", "exclusion", "doubtful", "prevention")
ANSWERS = ("keep", "drop", "edit", "later")
V1_KINDS = ("cancer", "screening", "treatment", "prevention")
SHEET_COLUMNS = [
    "section", "qid", "kind", "label_en", "en_title", "wikipedias", "wikidata", "english_article",
    "if_kept", "answer", "edit_to", "note",
]  # fmt: skip
#: Wikipedias with 100 or more topics in the first build: the core for comparisons.
CORE_MIN_TOPICS = 100
FEW_WIKIPEDIAS = 5
V1_TOPIC_FIELDS = [
    "qid", "kind", "label_en", "en_title", "icd10", "icd10cm", "icd11", "wikipedias",
    "few_wikipedias", "selected_by", "provenance", "model",
]  # fmt: skip
EXCLUDE_FIELDS = ["qid", "label_en", "reason", "provenance", "model"]


def wikidata_url(qid: str) -> str:
    return f"https://www.wikidata.org/wiki/{qid}"


def en_url(title: str | None) -> str:
    return f"https://en.wikipedia.org/wiki/{title.replace(' ', '_')}" if title else ""


def read_titles(path: Path | str) -> dict[str, dict[str, str]]:
    """``{qid: {project: title}}`` from a ``qid,project,title`` file."""
    out: dict[str, dict[str, str]] = {}
    with Path(path).open(newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            out.setdefault(r["qid"], {})[r["project"]] = r["title"]
    return out


def prevention_candidates(
    client: WikimediaClient, root: Path | str
) -> tuple[list[Topic], dict[str, dict[str, str]], list[str]]:
    """The prevention topics, their titles per Wikipedia, and the titles that did not resolve."""
    cache = Path(root) / "data" / "interim" / "topics"
    resolved = cached_resolve(client, list(PREVENTION_TITLES), cache / "resolved_prevention.json")
    qids = [r.qid for r in resolved.values() if r.qid]
    unresolved = [t for t, r in resolved.items() if not r.qid]
    rows = (
        cached_sparql(
            client,
            SEED_ARTICLES_QUERY % " ".join(f"wd:{q}" for q in qids),
            cache / "wdqs_prevention.json",
        )
        if qids
        else []
    )
    items = collect_articles(rows)
    topics = []
    for title in PREVENTION_TITLES:
        found = resolved.get(title)
        if not found or not found.qid:
            continue
        item = items.get(found.qid, {"label": None, "titles": {}})
        topics.append(
            Topic(
                qid=found.qid, kind="prevention", label_en=item["label"], en_title=found.title,
                wikipedias=len(item["titles"]), selected_by="seed_list",
                provenance="llm_generated_unreviewed", model=SEED_MODEL,
            )
        )  # fmt: skip
    return topics, {q: v["titles"] for q, v in items.items()}, unresolved


def sheet_rows(
    topics: list[Topic],
    exclusions: list[dict[str, str]],
    prevention: list[Topic],
    cancer_items: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """The rows to review, in sheet order."""
    out: list[dict[str, Any]] = []

    def row(section: str, t: Topic | None, **kw: Any) -> dict[str, Any]:
        base = {
            "section": section, "qid": t.qid if t else "", "kind": t.kind if t else "",
            "label_en": (t.label_en if t else "") or "",
            "en_title": (t.en_title if t else "") or "",
            "wikipedias": t.wikipedias if t else 0, "answer": "", "edit_to": "", "note": "",
        }  # fmt: skip
        base.update(kw)
        base["wikidata"] = wikidata_url(base["qid"])
        base["english_article"] = en_url(base["en_title"] or None)
        return base

    seed = [t for t in topics if t.selected_by == "seed_list"]
    order = {k: i for i, k in enumerate(KINDS)}
    for t in sorted(seed, key=lambda t: (order[t.kind], (t.en_title or "").lower())):
        if t.kind == "drug":
            out.append(row("seed", t, if_kept="waits for 0.2.0 (decided)", answer="later"))
        else:
            out.append(row("seed", t, if_kept=f"in v1 as {t.kind}"))
    for ex in exclusions:
        item = cancer_items.get(ex["qid"], {"titles": {}, "label": ex["label_en"]})
        out.append(
            {
                "section": "exclusion", "qid": ex["qid"], "kind": "cancer",
                "label_en": ex["label_en"], "en_title": item["titles"].get("en.wikipedia", ""),
                "wikipedias": len(item["titles"]), "answer": "", "edit_to": "", "note": "",
                "if_kept": f"stays out of v1: {ex['reason']}",
                "wikidata": wikidata_url(ex["qid"]),
                "english_article": en_url(item["titles"].get("en.wikipedia")),
            }
        )  # fmt: skip
    by_qid = {t.qid: t for t in topics}
    for qid, why in DOUBTFUL.items():
        t = by_qid.get(qid)
        if t is not None:
            out.append(row("doubtful", t, if_kept=f"in v1 as a cancer ({why})"))
    for t in prevention:
        out.append(row("prevention", t, if_kept="in v1 as prevention"))
    return out


READ_ME = [
    "CancerPulse topic review, version 1",
    "",
    "Each row on the Review sheet is an item a person must look at before topic set v1 is frozen.",
    "Answer in the 'answer' column (a list): keep, drop or edit. 'later' is for the named drugs",
    "(they wait for 0.2.0); you may leave those as they are.",
    "",
    "What keep means depends on the section; the 'if_kept' column says it:",
    "  seed: rows drafted by a language model (screening tests, treatments, two general cancer",
    "        topics, and the named drugs). keep = in v1 as that kind.",
    "  exclusion: items with a malignant ICD code that are not cancers. keep = stays out of v1.",
    "        drop = the item comes back into v1 as a cancer.",
    "  doubtful: items the ICD-code rule let in whose labels do not read as cancers.",
    "        keep = stays in v1 as a cancer; drop = moves to the exclusion list.",
    "  prevention: the new kind. keep = in v1 as prevention.",
    "",
    "edit: write what it should be in 'edit_to', as kind=<kind> (cancer, screening, treatment,",
    "prevention) and, or, title=<English Wikipedia title>. Example: kind=prevention.",
    "note: anything else; a note on a dropped exclusion or doubtful row becomes its reason.",
    "",
    "An empty answer stops the next step, so every row needs one (except the drugs).",
    "Provenance after the review: kept rows become llm_drafted_human_validated; edited rows",
    "llm_drafted_human_edited. Save the file in place when you are done.",
]


def write_sheet(path: Path | str, rows: list[dict[str, Any]]) -> None:
    """The review workbook: a Read me sheet and a Review sheet with an answer list."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    readme = wb.active
    readme.title = "Read me"
    for i, line in enumerate(READ_ME, start=1):
        readme.cell(row=i, column=1, value=line)
    readme["A1"].font = Font(bold=True, size=13)
    readme.column_dimensions["A"].width = 100
    ws = wb.create_sheet("Review")
    ws.append(SHEET_COLUMNS)
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="E7E2D8")
    for r in rows:
        ws.append([r[c] for c in SHEET_COLUMNS])
    last = ws.max_row
    answer_col = SHEET_COLUMNS.index("answer") + 1
    letter = ws.cell(row=1, column=answer_col).column_letter
    dv = DataValidation(type="list", formula1='"' + ",".join(ANSWERS) + '"', allow_blank=True)
    dv.error = "Choose keep, drop, edit or later."
    ws.add_data_validation(dv)
    dv.add(f"{letter}2:{letter}{last}")
    answer_fill = PatternFill("solid", fgColor="FFF4CC")
    for i in range(2, last + 1):
        ws.cell(row=i, column=answer_col).fill = answer_fill
        for col in ("wikidata", "english_article"):
            cell = ws.cell(row=i, column=SHEET_COLUMNS.index(col) + 1)
            if cell.value:
                cell.hyperlink = cell.value
                cell.font = Font(color="1F4E79", underline="single")
    widths = {"section": 11, "qid": 11, "kind": 11, "label_en": 34, "en_title": 34,
              "wikipedias": 10, "wikidata": 14, "english_article": 16, "if_kept": 44,
              "answer": 9, "edit_to": 22, "note": 40}  # fmt: skip
    for i, col in enumerate(SHEET_COLUMNS, start=1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = widths[col]
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = f"A1:{ws.cell(row=1, column=len(SHEET_COLUMNS)).column_letter}{last}"
    wb.save(path)


def read_answers(path: Path | str) -> list[dict[str, str]]:
    """The Review sheet's rows, as text."""
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb["Review"]
    rows = list(ws.iter_rows(values_only=True))
    header = [str(h) for h in rows[0]]
    out = []
    for values in rows[1:]:
        if not any(v not in (None, "") for v in values):
            continue
        pairs = zip(header, values, strict=False)
        out.append({h: "" if v is None else str(v).strip() for h, v in pairs})
    wb.close()
    return out


class ReviewError(ValueError):
    """The answers cannot be applied as they are."""


@dataclass
class Edit:
    kind: str | None = None
    title: str | None = None


def parse_edit(text: str) -> Edit:
    edit = Edit()
    for part in [p.strip() for p in text.replace(";", ",").split(",") if p.strip()]:
        key, _, value = part.partition("=")
        key, value = key.strip().lower(), value.strip()
        if key == "kind" and value in V1_KINDS:
            edit.kind = value
        elif key == "title" and value:
            edit.title = value
        else:
            raise ReviewError(f"cannot read the edit {text!r}: write kind=<kind> or title=<title>")
    if edit.kind is None and edit.title is None:
        raise ReviewError("an edit row needs kind=<kind> or title=<title> in edit_to")
    return edit


@dataclass
class Frozen:
    topics: list[Topic]
    titles: dict[str, dict[str, str]]
    exclusions: list[dict[str, str]]
    counts: dict[str, Any] = field(default_factory=dict)


def check_answers(answers: list[dict[str, str]]) -> None:
    missing = [a["qid"] for a in answers if a["answer"] == "" and a["section"] in SECTIONS]
    if missing:
        raise ReviewError(f"{len(missing)} rows have no answer yet: {', '.join(missing[:10])}")
    bad = sorted({a["answer"] for a in answers} - set(ANSWERS))
    if bad:
        raise ReviewError(f"answers must be keep, drop, edit or later, not {bad}")
    later = [a["qid"] for a in answers if a["answer"] == "later" and a["kind"] != "drug"]
    if later:
        raise ReviewError(f"'later' is only for the named drugs: {later}")


def freeze(
    answers: list[dict[str, str]],
    topics: list[Topic],
    titles: dict[str, dict[str, str]],
    exclusions: list[dict[str, str]],
    prevention: list[Topic],
    prevention_titles: dict[str, dict[str, str]],
    cancer_items: dict[str, dict[str, Any]],
    edited_titles: dict[str, tuple[Topic, dict[str, str]]] | None = None,
) -> Frozen:
    """Apply the answers: the v1 topics, their titles, the exclusion list and counts.

    ``edited_titles`` maps an edited row's qid to the topic and titles of the item its new
    English title resolved to (looked up by the caller).
    """
    check_answers(answers)
    edited_titles = edited_titles or {}
    by_section = {(a["section"], a["qid"]): a for a in answers}
    counts: Counter[str] = Counter(f"{a['section']}:{a['answer']}" for a in answers)
    v1: dict[str, Topic] = {}
    out_titles: dict[str, dict[str, str]] = {}

    def add(t: Topic, t_titles: dict[str, str]) -> None:
        v1[t.qid] = t.model_copy(update={"wikipedias": len(t_titles)})
        out_titles[t.qid] = dict(t_titles)

    def reviewed(t: Topic, answer: str, edit: Edit | None) -> Topic:
        if answer == "keep":
            return t.model_copy(update={"provenance": "llm_drafted_human_validated"})
        update: dict[str, Any] = {"provenance": "llm_drafted_human_edited"}
        if edit and edit.kind:
            update["kind"] = edit.kind
        return t.model_copy(update=update)

    for t in topics:
        if t.kind not in V1_KINDS and t.selected_by != "seed_list":
            continue
        if t.selected_by == "seed_list":
            a = by_section.get(("seed", t.qid))
            if a is None:
                raise ReviewError(f"the seed row {t.qid} is not on the sheet")
            if a["answer"] in ("drop", "later"):
                continue
            edit = parse_edit(a["edit_to"]) if a["answer"] == "edit" else None
            if edit and edit.title:
                if t.qid not in edited_titles:
                    raise ReviewError(f"{t.qid}: the new title {edit.title!r} was not looked up")
                new, new_titles = edited_titles[t.qid]
                add(reviewed(new.model_copy(update={"kind": t.kind}), "edit", edit), new_titles)
                continue
            add(reviewed(t, a["answer"], edit), titles.get(t.qid, {}))
            continue
        a = by_section.get(("doubtful", t.qid))
        if a is not None and a["answer"] == "drop":
            continue
        if a is not None and a["answer"] == "edit":
            edit = parse_edit(a["edit_to"])
            add(t.model_copy(update={"kind": edit.kind or t.kind}), titles.get(t.qid, {}))
            continue
        add(t, titles.get(t.qid, {}))

    for t in prevention:
        a = by_section.get(("prevention", t.qid))
        if a is None:
            raise ReviewError(f"the prevention row {t.qid} is not on the sheet")
        if a["answer"] == "drop":
            continue
        edit = parse_edit(a["edit_to"]) if a["answer"] == "edit" else None
        add(reviewed(t, a["answer"], edit), prevention_titles.get(t.qid, {}))

    kept_out: list[dict[str, str]] = []
    for ex in exclusions:
        a = by_section.get(("exclusion", ex["qid"]))
        if a is None:
            raise ReviewError(f"the exclusion row {ex['qid']} is not on the sheet")
        if a["answer"] == "keep":
            kept_out.append({**ex, "provenance": "llm_drafted_human_validated"})
            continue
        item = cancer_items.get(ex["qid"], {"label": ex["label_en"], "titles": {}, "icd10": set(),
                                            "icd10cm": set(), "icd11": set()})  # fmt: skip
        kind = "cancer"
        if a["answer"] == "edit":
            edit = parse_edit(a["edit_to"])
            kind = edit.kind or kind
            kept_out.append({**ex, "reason": ex["reason"] + f" (in v1 as {kind})",
                             "provenance": "llm_drafted_human_edited"})  # fmt: skip
        t = Topic(
            qid=ex["qid"], kind=kind, label_en=item.get("label") or ex["label_en"],
            en_title=item["titles"].get("en.wikipedia"),
            icd10=tuple(sorted(item.get("icd10", ()))) if kind == "cancer" else (),
            icd10cm=tuple(sorted(item.get("icd10cm", ()))) if kind == "cancer" else (),
            icd11=tuple(sorted(item.get("icd11", ()))) if kind == "cancer" else (),
            wikipedias=len(item["titles"]),
            selected_by="seed_list" if kind != "cancer" else "icd10_c" if item.get("icd10")
            else "icd10cm_c" if item.get("icd10cm") else "icd11_malignant",
            provenance="rule_selected" if kind == "cancer" else "llm_drafted_human_edited",
            model=None if kind == "cancer" else SEED_MODEL,
        )  # fmt: skip
        add(t, item["titles"])

    for qid in DOUBTFUL:
        a = by_section.get(("doubtful", qid))
        if a is not None and a["answer"] == "drop":
            t = next((x for x in topics if x.qid == qid), None)
            kept_out.append(
                {"qid": qid, "label_en": (t.label_en if t else "") or "",
                 "reason": a["note"] or f"not a cancer ({DOUBTFUL[qid]}; maintainer's review)",
                 "provenance": "human_written", "model": ""}
            )  # fmt: skip

    frozen_topics = sorted(v1.values(), key=lambda t: (V1_KINDS.index(t.kind), int(t.qid[1:])))
    kinds = Counter(t.kind for t in frozen_topics)
    series = sum(len(out_titles[t.qid]) for t in frozen_topics)
    return Frozen(
        topics=frozen_topics,
        titles={t.qid: out_titles[t.qid] for t in frozen_topics},
        exclusions=kept_out,
        counts={
            "answers": dict(sorted(counts.items())),
            "topics": dict(sorted(kinds.items())),
            "topics_all": len(frozen_topics),
            "series": series,
            "few_wikipedias": sum(1 for t in frozen_topics if t.wikipedias < FEW_WIKIPEDIAS),
            "exclusions": len(kept_out),
            "provenance": dict(sorted(Counter(t.provenance for t in frozen_topics).items())),
        },
    )


def core_projects(languages_csv: Path | str, minimum: int = CORE_MIN_TOPICS) -> list[str]:
    """The Wikipedias with ``minimum`` or more topics in the first build (``languages.csv``)."""
    with Path(languages_csv).open(newline="", encoding="utf-8") as fh:
        return sorted(r["project"] for r in csv.DictReader(fh) if int(r["all"]) >= minimum)


def write_frozen(folder: Path | str, frozen: Frozen, core: list[str]) -> None:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "topics.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=V1_TOPIC_FIELDS)
        w.writeheader()
        for t in frozen.topics:
            row = t.model_dump()
            for key in ("icd10", "icd10cm", "icd11"):
                row[key] = "|".join(row[key])
            row["few_wikipedias"] = int(t.wikipedias < FEW_WIKIPEDIAS)
            w.writerow({k: "" if row.get(k) is None else row[k] for k in V1_TOPIC_FIELDS})
    with (folder / "series.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["qid", "project", "title", "core"])
        for t in frozen.topics:
            for project, title in sorted(frozen.titles[t.qid].items()):
                w.writerow([t.qid, project, title, int(project in core)])
    with (folder / "exclude.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=EXCLUDE_FIELDS)
        w.writeheader()
        for ex in frozen.exclusions:
            w.writerow({k: ex.get(k) or "" for k in EXCLUDE_FIELDS})
    counts = {**frozen.counts, "core_wikipedias": core}
    (folder / "review_counts.json").write_text(json.dumps(counts, indent=1) + "\n", "utf-8")


def read_series(path: Path | str) -> list[dict[str, str]]:
    with Path(path).open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def load_build(root: Path | str) -> tuple[list[Topic], dict[str, dict[str, str]], list[dict]]:
    """The first build: topics, titles and the exclusion list."""
    root = Path(root)
    topics = read_topics(root / "data" / "topics" / "topics.csv")
    titles = read_titles(root / "data" / "interim" / "topics" / "titles.csv")
    excl_path = root / "data" / "topics" / "exclude.csv"
    with excl_path.open(newline="", encoding="utf-8") as fh:
        exclusions = list(csv.DictReader(fh))
    assert set(read_exclusions(excl_path)) == {e["qid"] for e in exclusions}
    return topics, titles, exclusions


def load_cancer_items(root: Path | str) -> dict[str, dict[str, Any]]:
    path = Path(root) / "data" / "interim" / "topics" / "wdqs_cancers.json"
    return collect_articles(json.loads(path.read_text(encoding="utf-8")))
