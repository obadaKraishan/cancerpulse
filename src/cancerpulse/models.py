"""Records CancerPulse writes: topics, calendar events and (optional, schema only) public
figures' announced diagnoses.

All models are frozen and refuse unknown fields. Every record carries ``provenance``: who wrote
it. Rows copied from a source by code carry ``human_written`` (the source's people wrote them);
topics chosen by the fixed ICD-code rule and calendar events chosen by fixed rules from US
federal pages carry ``rule_selected`` (no language model chose or wrote them); rows a language
model proposed carry ``llm_generated_unreviewed`` until a person checks them, with the model's
name.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Provenance = Literal[
    "human_written",
    "rule_selected",
    "llm_drafted_human_edited",
    "llm_drafted_human_validated",
    "llm_generated_unreviewed",
]
LLM_PROVENANCE = frozenset(
    {"llm_drafted_human_edited", "llm_drafted_human_validated", "llm_generated_unreviewed"}
)
QID = r"^Q[1-9][0-9]*$"


class Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    provenance: Provenance
    model: str | None = Field(None, description="the model and its license, for LLM-touched rows")

    @model_validator(mode="after")
    def _model_named_for_llm_rows(self) -> Record:
        if self.provenance in LLM_PROVENANCE and not self.model:
            raise ValueError("a row a language model touched must name the model")
        if self.provenance in ("human_written", "rule_selected") and self.model:
            raise ValueError("a human-written or rule-selected row names no model")
        return self


class Topic(Record):
    """One Wikidata item followed in every Wikipedia that has an article on it."""

    qid: str = Field(pattern=QID)
    kind: Literal["cancer", "screening", "treatment", "prevention", "drug"]
    label_en: str | None = None
    en_title: str | None = None
    icd10: tuple[str, ...] = ()
    icd10cm: tuple[str, ...] = ()
    icd11: tuple[str, ...] = ()
    wikipedias: int = Field(ge=0, description="Wikipedia language editions with an article")
    selected_by: Literal["icd10_c", "icd10cm_c", "icd11_malignant", "seed_list"]

    @model_validator(mode="after")
    def _rule_rows_are_rule_selected(self) -> Topic:
        if (self.selected_by != "seed_list") != (self.provenance == "rule_selected"):
            raise ValueError("rows the ICD-code rule chose, and only they, are rule_selected")
        return self


class CalendarEvent(Record):
    """A dated event that may move attention: dates, names and links only."""

    event_id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]*$")
    kind: Literal["awareness_month", "awareness_week", "awareness_day", "guideline", "approval"]
    name: str = Field(min_length=3, description="the name as the source gives it")
    start: date
    end: date | None = None
    country: str | None = Field(None, pattern=r"^[A-Z]{2}$", description="None for worldwide")
    body: str = Field(description="who set or published it")
    source_url: str = Field(pattern=r"^https://")
    source_date: date | None = Field(None, description="the date the source gives the event")
    retrieved: date
    topics: tuple[str, ...] = Field((), description="Wikidata ids of the topics it concerns")
    read_from: str | None = Field(
        None,
        pattern=r"^https://",
        description="an archived copy of the source page, when the page was read through one",
    )

    @field_validator("topics")
    @classmethod
    def _qids(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        import re

        bad = [q for q in value if not re.fullmatch(QID, q)]
        if bad:
            raise ValueError(f"not Wikidata ids: {bad}")
        return value

    @model_validator(mode="after")
    def _end_after_start(self) -> CalendarEvent:
        if self.end is not None and self.end < self.start:
            raise ValueError("an event cannot end before it starts")
        return self


class PublicFigureDiagnosis(Record):
    """A diagnosis a public figure made public, as their own Wikipedia article states it.

    Schema only: CancerPulse collects no people unless the maintainer decides to. The rules:
    the person disclosed it themselves; their own article states it with a citation; the person
    was an adult when it was made public; nothing else about their health is recorded.
    """

    person_qid: str = Field(pattern=QID)
    cancer_as_stated: str = Field(min_length=3)
    made_public: date
    article_url: str = Field(
        pattern=r"^https://[a-z-]+\.wikipedia\.org/w/index\.php\?.*oldid=\d+",
        description="the person's own article, at the revision read",
    )
    citation_url: str = Field(pattern=r"^https?://", description="the source that article cites")
    self_disclosed: bool
    adult_when_made_public: bool
    topic_qid: str | None = Field(None, pattern=QID)

    @model_validator(mode="after")
    def _only_adults_who_disclosed_it_themselves(self) -> PublicFigureDiagnosis:
        if not self.self_disclosed:
            raise ValueError("only diagnoses the person made public themselves")
        if not self.adult_when_made_public:
            raise ValueError("no minors")
        return self
