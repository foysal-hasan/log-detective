"""Adding logs, analysing them in the background, reading them and keeping notes."""

from __future__ import annotations

import asyncio
from uuid import UUID

from foundation.domain.errors import Conflict, LimitReached, NotFound
from foundation.domain.plans import PLANS
from foundation.domain.redaction import redact
from products.log_detective.domain.anomalies import analyse
from products.log_detective.domain.intake import clean_log, decode_log
from products.log_detective.domain.investigations import Investigation, InvestigationInfo, Status

from .ports import InvestigationUnits

ANALYSE_JOB = "log_detective.analyse"
STORAGE_ITEM = 50_000  # Characters of log that count as one item of a plan's storage.
NOT_FOUND = "There is no such investigation."


class Investigations:
    def __init__(self, units: InvestigationUnits):
        self._units = units

    async def add_file(self, org_id: UUID, name: str, data: bytes, actor: str) -> Investigation:
        return await self.add(org_id, name, decode_log(data), actor)

    async def add(self, org_id: UUID, name: str, text: str, actor: str) -> Investigation:
        """Cleaning happens here and not in the job, because a job could only read secrets that were saved."""
        log = await asyncio.to_thread(clean_log, text)
        async with self._units(org_id) as unit:
            await unit.store.lock_storage()
            limit = PLANS[await unit.store.plan()].storage_items * STORAGE_ITEM
            if await unit.store.characters() + log.characters > limit:
                raise LimitReached(f"Your plan keeps {limit // 1_000_000} MB of logs. Delete some or upgrade.")
            investigation_id = await unit.store.add(redact(name.strip())[0][:200] or "Untitled log", log, actor)
            await unit.jobs.add(ANALYSE_JOB, {"investigation_id": str(investigation_id)}, org_id)
        return await self.get(org_id, investigation_id)

    async def analyse(self, org_id: UUID, investigation_id: UUID) -> None:
        async with self._units(org_id) as unit:
            investigation = await unit.store.get(investigation_id)
            if investigation is None or investigation.status is not Status.ANALYSING:
                return
            lines = await unit.store.lines(investigation_id, 1, investigation.lines)
        analysis = await asyncio.to_thread(analyse, lines)
        async with self._units(org_id) as unit:
            await unit.store.save_analysis(investigation_id, analysis)

    async def give_up(self, org_id: UUID, investigation_id: UUID) -> None:
        async with self._units(org_id) as unit:
            await unit.store.save_failure(investigation_id, "The app failed while analysing this log. Add it again.")

    async def get(self, org_id: UUID, investigation_id: UUID) -> Investigation:
        async with self._units(org_id) as unit:
            investigation = await unit.store.get(investigation_id)
        if investigation is None:
            raise NotFound(NOT_FOUND)
        return investigation

    async def page(self, org_id: UUID, before: UUID | None, limit: int) -> list[InvestigationInfo]:
        async with self._units(org_id) as unit:
            return await unit.store.page(before, limit)

    async def lines(self, org_id: UUID, investigation_id: UUID, start: int, count: int) -> tuple[int, list[str]]:
        """The number of lines in the log, and the lines that were asked for."""
        total = (await self.get(org_id, investigation_id)).lines
        async with self._units(org_id) as unit:
            return total, await unit.store.lines(investigation_id, start, start + count - 1)

    async def save_notes(
        self, org_id: UUID, investigation_id: UUID, revision: int, notes: str, actor: str
    ) -> Investigation:
        await self.get(org_id, investigation_id)
        async with self._units(org_id) as unit:
            if not await unit.store.save_notes(investigation_id, revision, redact(notes)[0], actor):
                raise Conflict("Someone else changed these notes. Copy your text, then open the investigation again.")
        return await self.get(org_id, investigation_id)

    async def delete(self, org_id: UUID, investigation_id: UUID) -> None:
        async with self._units(org_id) as unit:
            if not await unit.store.delete(investigation_id):
                raise NotFound(NOT_FOUND)
