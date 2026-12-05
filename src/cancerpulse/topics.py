"""The topic set: cancers, screening tests and treatments, as Wikidata items.

- **Cancers** are the items with an ICD-10 code (P494) in chapter C (malignant neoplasms) or an
  ICD-11 code (P7807) in blocks 2A to 2D (malignant neoplasms), found with one query on the
  Wikidata Query Service, which also returns their Wikipedia articles.
- **Screening tests and treatments** come from a hand-made seed list of English titles
  (``data/topics/seed.csv``), resolved to Wikidata ids by the English Wikipedia's API; their
  articles come from a second query.
- **Named drugs** are an option: a third query counts the items given as "drug or therapy used
  for treatment" (P2176) of the cancers, for the maintainer to decide on.

The set is written to ``data/topics/topics.csv`` (one row per item) and the titles per language
to ``data/interim/topics/titles.csv``.
"""

from __future__ import annotations

import csv
import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import asdict
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from cancerpulse.client import WikimediaClient
from cancerpulse.models import Topic
from cancerpulse.wikidata import Resolved, resolve_titles, sparql

PROBE_QUERY = 'SELECT ?item WHERE { ?item wdt:P494 "C50" . } LIMIT 10'

CANCER_FILTER = """
      { ?item wdt:P494 ?c10 . FILTER(REGEX(?c10, "^C[0-9]")) }
      UNION
      { ?item wdt:P4229 ?ccm . FILTER(REGEX(?ccm, "^C[0-9]")) }
      UNION
      { ?item wdt:P7807 ?c11 . FILTER(REGEX(?c11, "^2[A-D]")) }"""

ARTICLES = """
  OPTIONAL { ?article schema:about ?item ; schema:name ?title .
             FILTER(CONTAINS(STR(?article), ".wikipedia.org/")) }"""

CANCERS_QUERY = (
    """
SELECT ?item ?label ?icd10 ?icd10cm ?icd11 ?article ?title WHERE {
  { SELECT ?item (GROUP_CONCAT(DISTINCT ?c10; separator="|") AS ?icd10)
                 (GROUP_CONCAT(DISTINCT ?ccm; separator="|") AS ?icd10cm)
                 (GROUP_CONCAT(DISTINCT ?c11; separator="|") AS ?icd11) WHERE {"""
    + CANCER_FILTER
    + """
    } GROUP BY ?item }
  OPTIONAL { ?item rdfs:label ?label . FILTER(LANG(?label) = "en") }"""
    + ARTICLES
    + "\n}\n"
)

SEED_ARTICLES_QUERY = (
    """
SELECT ?item ?label ?article ?title WHERE {
  VALUES ?item { %s }
  OPTIONAL { ?item rdfs:label ?label . FILTER(LANG(?label) = "en") }"""
    + ARTICLES
    + "\n}\n"
)

DRUGS_QUERY = (
    """
SELECT ?drug ?label (COUNT(DISTINCT ?item) AS ?cancers) (SAMPLE(?n) AS ?sitelinks) WHERE {
  { SELECT DISTINCT ?item WHERE {"""
    + CANCER_FILTER
    + """
  } }
  ?item wdt:P2176 ?drug .
  ?drug wikibase:sitelinks ?n .
  OPTIONAL { ?drug rdfs:label ?label . FILTER(LANG(?label) = "en") }
} GROUP BY ?drug ?label
"""
)

KINDS = ("cancer", "screening", "treatment", "prevention", "drug")
SEED_FIELDS = ["kind", "en_title", "note"]
TOPIC_FIELDS = [
    "qid", "kind", "label_en", "en_title", "icd10", "icd10cm", "icd11", "wikipedias",
    "selected_by", "provenance", "model",
]  # fmt: skip
CODE_FIELDS = ("icd10", "icd10cm", "icd11")
SEED_MODEL = "claude-opus-5-5 (Anthropic; proprietary)"


def project_of(article_url: str) -> str | None:
    """``https://de.wikipedia.org/wiki/X`` -> ``de.wikipedia``; None for other hosts."""
    host = urlsplit(article_url).netloc
    match = re.fullmatch(r"([a-z0-9-]+)\.wikipedia\.org", host)
    return f"{match.group(1)}.wikipedia" if match else None


def title_of(article_url: str) -> str:
    """The title in an article URL, with spaces."""
    return unquote(urlsplit(article_url).path.split("/wiki/", 1)[-1]).replace("_", " ")


def read_seed(path: Path | str) -> list[dict[str, str]]:
    with Path(path).open(newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r["en_title"].strip()]
    bad = [r for r in rows if r["kind"] not in KINDS]
    if bad:
        raise ValueError(f"unknown kinds in the seed list: {sorted({r['kind'] for r in bad})}")
    return rows


def collect_articles(rows: Iterable[dict[str, str]]) -> dict[str, dict[str, Any]]:
    """Group query rows by item: English label, codes and ``{project: title}``."""
    items: dict[str, dict[str, Any]] = {}
    for row in rows:
        item = items.setdefault(
            row["item"],
            {"label": None, "icd10": set(), "icd10cm": set(), "icd11": set(), "titles": {}},
        )
        if row.get("label"):
            item["label"] = row["label"]
        for key in ("icd10", "icd10cm", "icd11"):
            item[key].update(c for c in row.get(key, "").split("|") if c)
        if row.get("article"):
            project = project_of(row["article"])
            if project:
                item["titles"][project] = row.get("title") or title_of(row["article"])
    return items


def is_article_title(title: str | None) -> bool:
    """False for titles outside the article namespace (templates, categories, portals)."""
    return not (title and re.match(r"(Template|Category|Portal|Wikipedia|Module):", title))


def read_exclusions(path: Path | str) -> dict[str, str]:
    """``{qid: reason}`` from a reviewed exclusion list; empty when there is none."""
    path = Path(path)
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as fh:
        return {r["qid"]: r["reason"] for r in csv.DictReader(fh)}


def cancer_topics(
    items: dict[str, dict[str, Any]], exclude: dict[str, str] | None = None
) -> list[Topic]:
    """One topic per item with an ICD-10 (or ICD-10-CM) C code or an ICD-11 2A-2D code and at
    least one Wikipedia article; items on the exclusion list and non-article items are left out.
    """
    exclude = exclude or {}
    out = []
    for qid, item in sorted(items.items(), key=lambda kv: int(kv[0][1:])):
        if not item["titles"] or qid in exclude:
            continue
        if not is_article_title(item["titles"].get("en.wikipedia") or item["label"]):
            continue
        out.append(
            Topic(
                qid=qid,
                kind="cancer",
                label_en=item["label"],
                en_title=item["titles"].get("en.wikipedia"),
                icd10=tuple(sorted(item["icd10"])),
                icd10cm=tuple(sorted(item["icd10cm"])),
                icd11=tuple(sorted(item["icd11"])),
                wikipedias=len(item["titles"]),
                selected_by=(
                    "icd10_c"
                    if item["icd10"]
                    else "icd10cm_c"
                    if item["icd10cm"]
                    else "icd11_malignant"
                ),
                provenance="rule_selected",
            )
        )
    return out


def seed_topics(
    seed: list[dict[str, str]],
    resolved: dict[str, Any],
    items: dict[str, dict[str, Any]],
    taken: set[str],
) -> tuple[list[Topic], list[str]]:
    """Topics for the seed rows; returns them and the titles that did not resolve.

    A seed item that is already a cancer topic (``taken``) is not added twice.
    """
    out: list[Topic] = []
    unresolved: list[str] = []
    seen = set(taken)
    for row in seed:
        found = resolved.get(row["en_title"])
        if found is None or found.qid is None:
            unresolved.append(row["en_title"])
            continue
        if found.qid in seen:
            continue
        seen.add(found.qid)
        item = items.get(found.qid, {"label": None, "titles": {}})
        out.append(
            Topic(
                qid=found.qid,
                kind=row["kind"],
                label_en=item["label"],
                en_title=found.title,
                wikipedias=len(item["titles"]),
                selected_by="seed_list",
                provenance="llm_generated_unreviewed",
                model=SEED_MODEL,
            )
        )
    return out, unresolved


def language_counts(topics: list[Topic], titles: dict[str, dict[str, str]]) -> list[dict[str, Any]]:
    """For each Wikipedia, how many topics of each kind have an article there."""
    counts: dict[str, Counter[str]] = defaultdict(Counter)
    for topic in topics:
        for project in titles.get(topic.qid, {}):
            counts[project][topic.kind] += 1
            counts[project]["all"] += 1
    rows = [{"project": p, **{k: c[k] for k in (*KINDS, "all")}} for p, c in counts.items()]
    return sorted(rows, key=lambda r: (-r["all"], r["project"]))


def write_topics(path: Path | str, topics: list[Topic]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=TOPIC_FIELDS)
        writer.writeheader()
        for t in topics:
            row = t.model_dump()
            for key in CODE_FIELDS:
                row[key] = "|".join(getattr(t, key))
            writer.writerow({k: row[k] if row[k] is not None else "" for k in TOPIC_FIELDS})


def read_topics(path: Path | str) -> list[Topic]:
    with Path(path).open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    out = []
    for r in rows:
        out.append(
            Topic(
                qid=r["qid"],
                kind=r["kind"],
                label_en=r["label_en"] or None,
                en_title=r["en_title"] or None,
                icd10=tuple(c for c in r["icd10"].split("|") if c),
                icd10cm=tuple(c for c in r["icd10cm"].split("|") if c),
                icd11=tuple(c for c in r["icd11"].split("|") if c),
                wikipedias=int(r["wikipedias"]),
                selected_by=r["selected_by"],
                provenance=r["provenance"],
                model=r["model"] or None,
            )
        )
    return out


def write_rows(path: Path | str, fields: list[str], rows: Iterable[dict[str, Any]]) -> int:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
            n += 1
    return n


def cached_sparql(client: WikimediaClient, query: str, path: Path) -> list[dict[str, str]]:
    """The query's rows, from ``path`` when an earlier run saved them, else from the service.

    Rows are saved as soon as they arrive, so a step that stops later never sends a query
    again that has already been answered.
    """
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    rows = sparql(client, query)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    return rows


def cached_resolve(client: WikimediaClient, titles: list[str], path: Path) -> dict[str, Resolved]:
    """English titles to Wikidata ids (the English Wikipedia's API), saved once and reused."""
    if path.exists():
        return {k: Resolved(**v) for k, v in json.loads(path.read_text(encoding="utf-8")).items()}
    found = resolve_titles(client, titles, "en.wikipedia")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({k: asdict(v) for k, v in found.items()}, ensure_ascii=False), encoding="utf-8"
    )
    return found


def build(
    client: WikimediaClient,
    seed_path: Path | str,
    root: Path | str,
    say: Any = print,
) -> dict[str, Any]:
    """Run the topic queries and write the topic set. Returns a summary."""
    root = Path(root)
    cache = root / "data" / "interim" / "topics"
    seed = read_seed(seed_path)
    exclude = read_exclusions(Path(seed_path).with_name("exclude.csv"))
    cancer_rows = cached_sparql(client, CANCERS_QUERY, cache / "wdqs_cancers.json")
    items = collect_articles(cancer_rows)
    cancers = cancer_topics(items, exclude)
    say(
        f"cancers: {len(items):,} items with a code, {len(cancers):,} kept "
        f"({len(exclude):,} on the exclusion list)"
    )
    resolved = cached_resolve(client, [r["en_title"] for r in seed], cache / "resolved.json")
    qids = sorted({r.qid for r in resolved.values() if r.qid}, key=lambda q: int(q[1:]))
    seed_rows = cached_sparql(
        client,
        SEED_ARTICLES_QUERY % " ".join(f"wd:{q}" for q in qids),
        cache / "wdqs_seed.json",
    )
    seed_items = collect_articles(seed_rows)
    others, unresolved = seed_topics(seed, resolved, seed_items, {t.qid for t in cancers})
    say(f"seed: {len(others):,} topics, {len(unresolved):,} titles not found")
    drug_rows = cached_sparql(client, DRUGS_QUERY, cache / "wdqs_drugs.json")
    topics = cancers + others
    titles = {q: v["titles"] for q, v in {**items, **seed_items}.items()}
    write_topics(root / "data" / "topics" / "topics.csv", topics)
    write_rows(
        root / "data" / "interim" / "topics" / "titles.csv",
        ["qid", "project", "title"],
        (
            {"qid": t.qid, "project": p, "title": title}
            for t in topics
            for p, title in sorted(titles.get(t.qid, {}).items())
        ),
    )
    languages = language_counts(topics, titles)
    write_rows(root / "data" / "topics" / "languages.csv", ["project", *KINDS, "all"], languages)
    write_rows(
        root / "data" / "interim" / "topics" / "drug_candidates.csv",
        ["drug", "label", "cancers", "sitelinks"],
        sorted(drug_rows, key=lambda r: -int(r.get("cancers", 0))),
    )
    return {
        "cancer_items_with_code": len(items),
        "topics": Counter(t.kind for t in topics),
        "unresolved_seed_titles": unresolved,
        "languages": len(languages),
        "drug_candidates": len(drug_rows),
    }
