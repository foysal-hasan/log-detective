"""HTTP routes. They translate between JSON and the use cases, and nothing else."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Query, UploadFile

from foundation.api.dependencies import PrincipalDep
from products.log_detective.application.explaining import Explaining
from products.log_detective.application.investigations import Investigations

from .schemas import InvestigationInfoOut, InvestigationOut, LinesOut, LogIn, NotesIn

Limit = Annotated[int, Query(ge=1, le=100)]
Before = Annotated[UUID | None, Query(description="Return investigations older than this id")]
SHOWN = 4000


def build_router(investigations: Investigations, explaining: Explaining, example: bytes) -> APIRouter:
    router = APIRouter(tags=["Log detective"])

    @router.post("/investigations", status_code=202)
    async def add_text(body: LogIn, who: PrincipalDep) -> InvestigationOut:
        """The analysis runs in the background. Read the investigation until its status is no longer `analysing`.
        Passwords, keys and tokens that are recognized are removed before the log is saved."""
        return InvestigationOut.model_validate(await investigations.add(who.org_id, body.name, body.text, who.actor))

    @router.post("/investigations/files", status_code=202)
    async def add_file(file: Annotated[UploadFile, File()], who: PrincipalDep) -> InvestigationOut:
        """One text file of up to 5 MB: ISO-timestamped text, syslog, web access logs or JSON lines."""
        name, data = file.filename or "Uploaded log", await file.read()
        return InvestigationOut.model_validate(await investigations.add_file(who.org_id, name, data, who.actor))

    @router.post("/investigations/example", status_code=202)
    async def add_example(who: PrincipalDep) -> InvestigationOut:
        """The log of an invented incident, to try the product with."""
        name = "Example: checkout incident"
        return InvestigationOut.model_validate(await investigations.add_file(who.org_id, name, example, who.actor))

    @router.get("/investigations")
    async def list_investigations(
        who: PrincipalDep, before: Before = None, limit: Limit = 50
    ) -> list[InvestigationInfoOut]:
        """Your organization's investigations, newest first, without the analysis."""
        found = await investigations.page(who.org_id, before, limit)
        return [InvestigationInfoOut.model_validate(i) for i in found]

    @router.get("/investigations/{investigation_id}")
    async def get_investigation(investigation_id: UUID, who: PrincipalDep) -> InvestigationOut:
        """One investigation with its timeline, findings, kinds of message, AI hypotheses and notes."""
        return InvestigationOut.model_validate(await investigations.get(who.org_id, investigation_id))

    @router.get("/investigations/{investigation_id}/lines")
    async def get_lines(
        investigation_id: UUID, who: PrincipalDep, start: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
        count: Annotated[int, Query(ge=1, le=500)] = 100,
    ) -> LinesOut:
        """Lines of the saved log, without the secrets that were removed. Lines are cut at 4,000 characters."""
        total, lines = await investigations.lines(who.org_id, investigation_id, start, count)
        return LinesOut(total=total, start=start, lines=[line[:SHOWN] for line in lines])

    @router.post("/investigations/{investigation_id}/hypotheses", status_code=202)
    async def explain(investigation_id: UUID, who: PrincipalDep) -> InvestigationOut:
        """Sends up to 220 lines to the AI. Read the investigation until `ai_status` is no longer `working`."""
        return InvestigationOut.model_validate(await explaining.start(who.org_id, investigation_id))

    @router.put("/investigations/{investigation_id}/notes")
    async def save_notes(investigation_id: UUID, body: NotesIn, who: PrincipalDep) -> InvestigationOut:
        """Replaces the team's notes. 409 when somebody saved others since the revision you send."""
        return InvestigationOut.model_validate(
            await investigations.save_notes(who.org_id, investigation_id, body.revision, body.notes, who.actor)
        )

    @router.delete("/investigations/{investigation_id}", status_code=204)
    async def delete_investigation(investigation_id: UUID, who: PrincipalDep) -> None:
        """Deletes the investigation with its log, hypotheses and notes."""
        await investigations.delete(who.org_id, investigation_id)

    return router
