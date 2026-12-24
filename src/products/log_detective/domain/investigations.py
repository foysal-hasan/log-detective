"""An investigation: one cleaned log, what stands out in it, and what people and the AI made of it."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID


class Status(StrEnum):
    ANALYSING = "analysing"
    READY = "ready"
    FAILED = "failed"


class AiStatus(StrEnum):
    NONE = "none"
    WORKING = "working"
    READY = "ready"
    FAILED = "failed"


@dataclass(frozen=True)
class CleanLog:
    """What is saved of an upload. `redacted` counts removed secrets, `cut` counts shortened lines."""

    lines: Sequence[str]
    characters: int
    redacted: int
    cut: int


@dataclass(frozen=True)
class InvestigationInfo:
    id: UUID
    name: str
    status: Status
    lines: int
    findings: int
    created_by: str
    created_at: datetime


@dataclass(frozen=True)
class Investigation(InvestigationInfo):
    redacted: int
    cut: int
    error: str | None
    analysis: Mapping[str, Any] | None
    ai_status: AiStatus
    ai_run: int
    hypotheses: Mapping[str, Any] | None
    ai_error: str | None
    notes: str
    notes_by: str | None
    revision: int
