"""Request and response shapes."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from products.log_detective.domain.hypotheses import Evidence, Hypothesis
from products.log_detective.domain.investigations import AiStatus, Status

MAX_LOG = 5_000_000


class LogIn(BaseModel):
    name: str = Field(default="", max_length=200)
    text: str = Field(min_length=1, max_length=MAX_LOG, description="Include a quiet period before the incident")


class NotesIn(BaseModel):
    notes: str = Field(max_length=20_000)
    revision: int = Field(ge=0, le=2**31 - 1, description="The revision you saw. A newer one gives a conflict")


class OnsetOut(BaseModel):
    line: int
    time: float


class BucketOut(BaseModel):
    start: float
    total: int
    errors: int


class TimelineOut(BaseModel):
    width: float = Field(description="Seconds in each bucket")
    buckets: list[BucketOut]


class TemplateOut(BaseModel):
    id: int
    text: str
    count: int
    level: str
    first_line: int
    lines: list[int]


class FindingOut(BaseModel):
    kind: str = Field(description="new, change, spike, silence or error")
    score: float
    title: str
    detail: str
    lines: list[int] = Field(description="Line numbers that support the finding")
    time: float | None = Field(description="Unix time in seconds")
    template: int | None


class AnalysisOut(BaseModel):
    events: int
    timed: int = Field(description="Events with a time that could be read")
    levels: dict[str, int]
    onset: OnsetOut | None = Field(description="Where errors began to rise")
    timeline: TimelineOut | None
    templates: list[TemplateOut] = Field(description="The 300 most frequent kinds of message")
    template_count: int
    findings: list[FindingOut] = Field(description="Strongest first")


class CheckedHypothesis(Hypothesis):
    rejected_evidence: list[Evidence] = Field(description="Quotes that are not on the line they cite")
    status: str


class HypothesesOut(BaseModel):
    hypotheses: list[CheckedHypothesis]
    missing_information: list[str]
    lines_sent: int


class InvestigationInfoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    status: Status
    lines: int
    findings: int
    created_by: str
    created_at: datetime


class InvestigationOut(InvestigationInfoOut):
    redacted: int = Field(description="Likely secrets that were removed before saving")
    cut: int = Field(description="Lines that were too long and were shortened")
    error: str | None
    analysis: AnalysisOut | None
    ai_status: AiStatus
    hypotheses: HypothesesOut | None
    ai_error: str | None = Field(description="Why the last attempt gave no hypotheses")
    notes: str
    notes_by: str | None
    revision: int = Field(description="Send this back with notes")


class LinesOut(BaseModel):
    total: int
    start: int
    lines: list[str]
