"""Connects the parts of log detective and hands them to the service."""

from __future__ import annotations

from pathlib import Path
from uuid import UUID

from foundation.infrastructure.jobs import Job
from foundation.services import ProductModule, Services

from .api.routes import build_router
from .application.explaining import EXPLAIN_JOB, PRODUCT, Explaining
from .application.investigations import ANALYSE_JOB, Investigations
from .infrastructure.store import PostgresInvestigationUnits

EXAMPLE = Path(__file__).parent / "data" / "checkout-incident.log"


def create(services: Services) -> ProductModule:
    units = PostgresInvestigationUnits(services.database)
    investigations, explaining = Investigations(units), Explaining(units, services.model)

    async def analyse(job: Job) -> None:
        await investigations.analyse(*_target(job))

    async def analyse_failed(job: Job) -> None:
        await investigations.give_up(*_target(job))

    async def explain(job: Job) -> None:
        await explaining.explain(*_target(job), job.payload["run"])

    async def explain_failed(job: Job) -> None:
        await explaining.give_up(*_target(job), job.payload["run"])

    return ProductModule(
        slug=PRODUCT,
        name="Log detective",
        summary="Find what changed in a log before the errors began, with the lines that show it.",
        router=build_router(investigations, explaining, EXAMPLE.read_bytes()),
        jobs={ANALYSE_JOB: analyse, EXPLAIN_JOB: explain},
        failed_jobs={ANALYSE_JOB: analyse_failed, EXPLAIN_JOB: explain_failed},
    )


def _target(job: Job) -> tuple[UUID, UUID]:
    if job.org_id is None:
        raise ValueError(f"{job.kind} needs an organization")
    return job.org_id, UUID(job.payload["investigation_id"])
