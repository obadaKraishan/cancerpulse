"""The released tables: one pydantic model per row (frozen, unknown fields refused) and the
Arrow schema of each table's Parquet files.

Not medical information: every table counts how often Wikipedia articles were read, and none
says anything about anyone's health. No table holds people.

- ``topics``: one row per Wikidata item followed.
- ``series``: one row per item and Wikipedia (an article series).
- ``views_language_daily``: daily views of each series, exact (Analytics API, agent ``user``),
  from the series' first day with views to the span's last day; zeros inside are true zeros.
- ``totals_daily``: each Wikipedia's daily total views (agent ``user``), the denominator, and
  for the core Wikipedias the views the API classes as ``automated``.
- ``views_country_daily``: the thin country table: Wikimedia's differentially private counts,
  as published, only where a page passed the release threshold (above 90 views for lower-risk
  countries); a missing row is never a zero.
- ``calendar``: dated events, with their sources.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

import pyarrow as pa
from pydantic import BaseModel, ConfigDict, Field, model_validator

from cancerpulse.models import QID, CalendarEvent, Topic

PROJECT = r"^[a-z0-9-]+\.wikipedia$"
COUNTRY_THRESHOLD = 90
#: The results of a rename check, one per series (``series.rename_check``).
RENAME_CHECKS = ("renamed", "no_rename_found", "new_page", "not_checked", "not_late")
#: A rename check's finding (``renames.check``) as the series' ``rename_check``.
RENAME_OUTCOMES = {
    "renamed": "renamed",
    "no_redirect": "no_rename_found",
    "no_move_found": "no_rename_found",
    "new_page": "new_page",
}
TABLES = (
    "topics", "series", "views_language_daily", "totals_daily", "views_country_daily",
    "calendar",
)  # fmt: skip


class Row(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class TopicRow(Topic):
    """A topic as released: the topic set's row and whether it has few Wikipedias."""

    few_wikipedias: bool = Field(description="an article in fewer than 5 Wikipedias")

    @model_validator(mode="after")
    def _few_is_fewer_than_five(self) -> TopicRow:
        if self.few_wikipedias != (self.wikipedias < 5):
            raise ValueError("few_wikipedias must be true exactly when wikipedias < 5")
        return self


class SeriesRow(Row):
    qid: str = Field(pattern=QID)
    project: str = Field(pattern=PROJECT)
    title: str = Field(min_length=1)
    core: bool = Field(description="one of the 23 Wikipedias with 100 or more topics")
    status: Literal[200, 404] = Field(description="the API's answer: 404 means no views at all")
    first_day: date | None = Field(description="the first day with views (rows start here)")
    last_day: date | None
    rows: int = Field(ge=0)
    total_views: int = Field(ge=0)
    late_start: bool = Field(description="the first day with views is after 2015-07-31")
    rename_check: Literal["renamed", "no_rename_found", "new_page", "not_checked", "not_late"]
    old_titles: str = Field("", description="'|'-separated old titles joined, from the move log")

    @model_validator(mode="after")
    def _days(self) -> SeriesRow:
        if self.status == 404 and (self.first_day or self.rows or self.total_views):
            raise ValueError("a series the API answered 404 has no days")
        if self.status == 200 and self.rows and (self.first_day is None or self.last_day is None):
            raise ValueError("a series with rows has a first and a last day")
        if self.first_day and self.last_day:
            if self.last_day < self.first_day:
                raise ValueError("last_day before first_day")
            if self.rows != (self.last_day - self.first_day).days + 1:
                raise ValueError("rows must cover every day from first_day to last_day")
        if (self.rename_check == "renamed") != bool(self.old_titles):
            raise ValueError("a renamed series has old titles, and only a renamed one")
        if self.rename_check == "not_late" and self.late_start:
            raise ValueError("a series that starts late is not 'not_late'")
        return self


class LanguageDay(Row):
    date: date
    qid: str = Field(pattern=QID)
    project: str = Field(pattern=PROJECT)
    views: int = Field(ge=0)


class TotalsDay(Row):
    date: date
    project: str = Field(pattern=PROJECT)
    views: int = Field(ge=0)
    views_automated: int | None = Field(
        None, ge=0, description="the core Wikipedias only, from 2020-04-29; empty otherwise"
    )


class CountryDay(Row):
    date: date
    qid: str = Field(pattern=QID)
    project: str = Field(pattern=PROJECT)
    country: str = Field(pattern=r"^[A-Z]{2}$")
    page_id: int = Field(ge=1, description="the page the file counts (an item can have two)")
    views_dp: int = Field(ge=COUNTRY_THRESHOLD, description="noisy, as published")
    release_threshold: Literal[90]


MODELS: dict[str, type[BaseModel]] = {
    "topics": TopicRow,
    "series": SeriesRow,
    "views_language_daily": LanguageDay,
    "totals_daily": TotalsDay,
    "views_country_daily": CountryDay,
    "calendar": CalendarEvent,
}

_S, _D, _I = pa.string(), pa.date32(), pa.int64()
ARROW: dict[str, pa.Schema] = {
    "topics": pa.schema(
        [("qid", _S), ("kind", _S), ("label_en", _S), ("en_title", _S), ("icd10", _S),
         ("icd10cm", _S), ("icd11", _S), ("wikipedias", _I), ("few_wikipedias", pa.bool_()),
         ("selected_by", _S), ("provenance", _S), ("model", _S)]
    ),
    "series": pa.schema(
        [("qid", _S), ("project", _S), ("title", _S), ("core", pa.bool_()), ("status", _I),
         ("first_day", _D), ("last_day", _D), ("rows", _I), ("total_views", _I),
         ("late_start", pa.bool_()), ("rename_check", _S), ("old_titles", _S)]
    ),
    "views_language_daily": pa.schema(
        [("date", _D), ("qid", _S), ("project", _S), ("views", _I)]
    ),
    "totals_daily": pa.schema(
        [("date", _D), ("project", _S), ("views", _I), ("views_automated", _I)]
    ),
    "views_country_daily": pa.schema(
        [("date", _D), ("qid", _S), ("project", _S), ("country", _S), ("page_id", _I),
         ("views_dp", _I), ("release_threshold", _I)]
    ),
    "calendar": pa.schema(
        [("event_id", _S), ("kind", _S), ("name", _S), ("start", _D), ("end", _D),
         ("country", _S), ("body", _S), ("source_url", _S), ("source_date", _D),
         ("retrieved", _D), ("topics", _S), ("read_from", _S), ("provenance", _S),
         ("model", _S)]
    ),
}  # fmt: skip

#: Columns whose values are '|'-joined lists in the files (tuples in the models).
LIST_COLUMNS = {"topics": ("icd10", "icd10cm", "icd11"), "calendar": ("topics",)}
#: Keys that must be unique in each table.
KEYS = {
    "topics": ("qid",),
    "series": ("qid", "project"),
    "views_language_daily": ("qid", "project", "date"),
    "totals_daily": ("project", "date"),
    "views_country_daily": ("qid", "project", "country", "date", "page_id"),
    "calendar": ("event_id",),
}


def to_model(table: str, row: dict) -> BaseModel:
    """A row read from a file (lists '|'-joined, empty strings as None) as its model."""
    values = dict(row)
    for col in LIST_COLUMNS.get(table, ()):
        values[col] = tuple(v for v in (values.get(col) or "").split("|") if v)
    for key, value in list(values.items()):
        if value == "" and key not in ("old_titles",):
            values[key] = None
    return MODELS[table](**values)
