"""Validated contracts at the model/tool trust boundary."""
from datetime import date
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class Contract(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Conditions(Contract):
    student: bool = False
    individual: bool = False
    min_days: int = Field(default=0, ge=0, le=730)
    cash_prize: bool = False
    required_terms: list[str] = Field(default_factory=list, max_length=10)
    preferences: list[str] = Field(default_factory=list, max_length=10)


class Search(Contract):
    sites: list[Literal['linkareer', 'allforyoung', 'campuspick']] = Field(min_length=1, max_length=3)
    query: str = Field(default='', max_length=200)
    limit: int = Field(default=100, ge=1, le=100)


class Detail(Contract):
    contest_id: str = Field(max_length=500)


class Details(Contract):
    contest_ids: list[str] = Field(min_length=1, max_length=12)


class Empty(Contract):
    pass


class UpdateConditions(Contract):
    conditions: Conditions


class Assessment(Contract):
    contest_id: str
    relevance: int = Field(ge=0, le=60)
    quote: str = Field(min_length=4, max_length=500)


class Finish(Contract):
    assessments: list[Assessment] = Field(default_factory=list, max_length=10)
    selected_ids: list[str] | None = Field(default=None, max_length=10)


class Decision(Contract):
    name: str
    arguments: dict
    purpose: str = Field(default='', max_length=300)
    tokens: int = Field(default=0, ge=0)


class ToolResult(Contract):
    ok: bool
    data: dict = Field(default_factory=dict)
    error: str | None = None


class Settings(Contract):
    max_iterations: int = Field(default=8, ge=1, le=100)
    max_tools: int = Field(default=15, ge=1, le=100)
    max_seconds: float = Field(default=120, gt=0, le=600)
    max_tokens: int = Field(default=32000, ge=1)
    max_output_tokens: int = Field(default=1800, ge=1)
    target_results: int = Field(default=3, ge=1, le=10)
    min_recommendation_score: int = Field(default=60, ge=0, le=100)
    min_relevance: int = Field(default=20, ge=0, le=60)
    max_recommendations: int = Field(default=5, ge=1, le=10)
    list_pages: int = Field(default=5, ge=1, le=10)
    max_source_records: int = Field(default=100, ge=10, le=200)
    max_details_per_source: int = Field(default=12, ge=1, le=18)
    today: date | None = None
