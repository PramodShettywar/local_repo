"""Structured meaning of a question. Shared by the rule parser, the LLM and the SQL compiler."""
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

Kind = Literal["metric", "compare", "drivers", "profitability", "adoption", "anomaly", "distribution", "sql", "clarify", "refuse"]


class Filter(BaseModel):
    dimension: str
    values: list[str]
    exclude: bool = False


class Intent(BaseModel):
    kind: Kind = "metric"
    metrics: list[str] = Field(default_factory=list)
    dimensions: list[str] = Field(default_factory=list)
    grain: Literal["month", "quarter", "year"] | None = None
    start: date | None = None
    end: date | None = None  # exclusive
    time_label: str = ""
    time_assumed: bool = False
    filters: list[Filter] = Field(default_factory=list)
    order: Literal["asc", "desc"] | None = None
    limit: int | None = None
    baseline: Literal["previous_year", "previous_period"] | None = None
    direction: Literal["decline", "growth"] | None = None
    min_amount: float | None = None
    max_amount: float | None = None
    field: str | None = None  # distribution field
    chart: str | None = None
    raw_sql: str | None = None
    wants_report: bool = False
    is_followup: bool = False
    message: str = ""  # reply for clarify / refuse
    notes: list[str] = Field(default_factory=list)
    unused_words: list[str] = Field(default_factory=list)
    confidence: float = 0.0
