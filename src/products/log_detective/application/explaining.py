"""The background job that asks the AI for root-cause hypotheses and checks its evidence."""

from __future__ import annotations

from uuid import UUID

from foundation.application.ports import LanguageModel
from foundation.domain.errors import Conflict, LimitReached, NotFound, Unavailable
from products.log_detective.domain.hypotheses import (
    INSTRUCTIONS,
    Hypotheses,
    build_prompt,
    choose_lines,
    outgoing,
    verify,
)
from products.log_detective.domain.investigations import AiStatus, Investigation, Status

from .investigations import NOT_FOUND
from .ports import InvestigationUnits

PRODUCT = "log-detective"
EXPLAIN_JOB = "log_detective.explain"


class Explaining:
    def __init__(self, units: InvestigationUnits, model: LanguageModel):
        self._units, self._model = units, model

    async def start(self, org_id: UUID, investigation_id: UUID) -> Investigation:
        async with self._units(org_id) as unit:
            investigation = await unit.store.get(investigation_id)
            if investigation is None:
                raise NotFound(NOT_FOUND)
            if investigation.status is not Status.READY:
                raise Conflict("This log has no finished analysis to explain.")
            run = await unit.store.start_ai(investigation_id)
            if run is None:
                raise Conflict("The AI is working on this log already.")
            await unit.jobs.add(EXPLAIN_JOB, {"investigation_id": str(investigation_id), "run": run}, org_id)
            started = await unit.store.get(investigation_id)
        if started is None:
            raise NotFound(NOT_FOUND)
        return started

    async def explain(self, org_id: UUID, investigation_id: UUID, run: int) -> None:
        async with self._units(org_id) as unit:
            found, plan = await unit.store.get(investigation_id), await unit.store.plan()
            if found is None or found.analysis is None or not _is_current(found, run):
                return
            lines = await unit.store.lines(investigation_id, 1, found.lines)
        sent = {n: outgoing(lines[n - 1]) for n in choose_lines(found.analysis, len(lines))}
        try:
            answer = await self._model.structured(
                org_id=org_id, plan=plan, product=PRODUCT, system=INSTRUCTIONS,
                prompt=build_prompt(found.analysis, sent, len(lines)), schema=Hypotheses,
            )
        except (LimitReached, Unavailable) as e:
            await self._fail(org_id, investigation_id, run, e.message)
            return
        async with self._units(org_id) as unit:
            await unit.store.save_hypotheses(investigation_id, run, verify(answer, sent))

    async def give_up(self, org_id: UUID, investigation_id: UUID, run: int) -> None:
        await self._fail(org_id, investigation_id, run, "The app failed while asking the AI. Ask again.")

    async def _fail(self, org_id: UUID, investigation_id: UUID, run: int, error: str) -> None:
        async with self._units(org_id) as unit:
            await unit.store.save_ai_failure(investigation_id, run, error)


def _is_current(investigation: Investigation, run: int) -> bool:
    return investigation.ai_status is AiStatus.WORKING and investigation.ai_run == run
