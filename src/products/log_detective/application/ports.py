"""Storage the investigations need. Each unit of work belongs to one organization."""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import AbstractAsyncContextManager
from typing import Any, Protocol
from uuid import UUID

from foundation.application.ports import JobQueue
from products.log_detective.domain.investigations import CleanLog, Investigation, InvestigationInfo


class InvestigationStore(Protocol):
    async def plan(self) -> str: ...
    async def lock_storage(self) -> None: ...
    async def characters(self) -> int:
        """The size of all saved logs."""

    async def add(self, name: str, log: CleanLog, actor: str) -> UUID: ...
    async def get(self, investigation_id: UUID) -> Investigation | None: ...
    async def page(self, before: UUID | None, limit: int) -> list[InvestigationInfo]: ...
    async def delete(self, investigation_id: UUID) -> bool: ...
    async def lines(self, investigation_id: UUID, first: int, last: int) -> list[str]: ...

    async def save_analysis(self, investigation_id: UUID, analysis: Mapping[str, Any]) -> bool:
        """Only while the log is being analysed."""

    async def save_failure(self, investigation_id: UUID, error: str) -> bool:
        """Only while the log is being analysed."""

    async def start_ai(self, investigation_id: UUID) -> int | None:
        """Return the new run number, or None if the AI is at work already."""

    async def save_hypotheses(self, investigation_id: UUID, run: int, hypotheses: Mapping[str, Any]) -> bool:
        """Only if this run is still the current one."""

    async def save_ai_failure(self, investigation_id: UUID, run: int, error: str) -> bool:
        """Only if this run is still the current one. Earlier hypotheses stay."""

    async def save_notes(self, investigation_id: UUID, revision: int, notes: str, actor: str) -> bool:
        """Only if nobody saved notes since this revision."""


class InvestigationUnit(Protocol):
    @property
    def store(self) -> InvestigationStore: ...
    @property
    def jobs(self) -> JobQueue: ...


class InvestigationUnits(Protocol):
    def __call__(self, org_id: UUID) -> AbstractAsyncContextManager[InvestigationUnit]: ...
