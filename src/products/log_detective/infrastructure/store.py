"""Investigations in Postgres. Row-level security limits every query to one organization, and every query names it.
A log is kept in pages, so showing a part of it does not load all of it."""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from psycopg.types.json import Jsonb

from foundation.infrastructure.database import Database, Row
from foundation.infrastructure.jobs import PostgresJobs
from foundation.infrastructure.organization_store import OrganizationStore
from products.log_detective.domain.investigations import AiStatus, CleanLog, Investigation, InvestigationInfo, Status

PAGE = 200
INFO = "id, name, status, lines, findings, created_by, created_at"
DETAILS = """redacted, cut, error, analysis, ai_status, ai_run, hypotheses, ai_error, notes, notes_by, revision"""


class PostgresInvestigations(OrganizationStore):
    async def lock_storage(self) -> None:
        await self._one("SELECT pg_advisory_xact_lock(hashtextextended('log_detective:' || %(org)s::text, 0))")

    async def characters(self) -> int:
        row = await self._one(
            "SELECT coalesce(sum(characters), 0)::bigint AS n FROM log_detective_investigations WHERE org_id = %(org)s"
        )
        return row["n"] if row else 0

    async def add(self, name: str, log: CleanLog, actor: str) -> UUID:
        row = await self._one(
            """INSERT INTO log_detective_investigations (org_id, name, lines, characters, redacted, cut, created_by)
               VALUES (%(org)s, %(name)s, %(lines)s, %(characters)s, %(redacted)s, %(cut)s, %(actor)s) RETURNING id""",
            name=name, lines=len(log.lines), characters=log.characters, redacted=log.redacted, cut=log.cut,
            actor=actor,
        )
        assert row is not None  # noqa: S101
        async with self._db.cursor() as cursor:
            await cursor.executemany(
                "INSERT INTO log_detective_pages (org_id, investigation_id, number, lines) VALUES (%s, %s, %s, %s)",
                [
                    (self._org, row["id"], start // PAGE, list(log.lines[start : start + PAGE]))
                    for start in range(0, len(log.lines), PAGE)
                ],
            )
        return row["id"]

    async def get(self, investigation_id: UUID) -> Investigation | None:
        row = await self._one(
            f"""SELECT {INFO}, {DETAILS} FROM log_detective_investigations
                WHERE org_id = %(org)s AND id = %(id)s""",  # noqa: S608
            id=investigation_id,
        )
        if row is None:
            return None
        values: Row = row | {"status": Status(row["status"]), "ai_status": AiStatus(row["ai_status"])}
        return Investigation(**values)

    async def page(self, before: UUID | None, limit: int) -> list[InvestigationInfo]:
        older = " AND id < %(before)s" if before else ""
        rows = await self._all(
            f"""SELECT {INFO} FROM log_detective_investigations WHERE org_id = %(org)s{older}
                ORDER BY id DESC LIMIT %(limit)s""",  # noqa: S608
            before=before, limit=limit,
        )
        return [_info(row) for row in rows]

    async def delete(self, investigation_id: UUID) -> bool:
        return await self._changed(
            "DELETE FROM log_detective_investigations WHERE org_id = %(org)s AND id = %(id)s", id=investigation_id
        )

    async def lines(self, investigation_id: UUID, first: int, last: int) -> list[str]:
        start = (first - 1) // PAGE
        rows = await self._all(
            """SELECT lines FROM log_detective_pages WHERE org_id = %(org)s AND investigation_id = %(id)s
               AND number BETWEEN %(start)s AND %(stop)s ORDER BY number""",
            id=investigation_id, start=start, stop=(last - 1) // PAGE,
        )
        lines = [line for row in rows for line in row["lines"]]
        return lines[first - 1 - start * PAGE : last - start * PAGE]

    async def save_analysis(self, investigation_id: UUID, analysis: Mapping[str, Any]) -> bool:
        return await self._changed(
            """UPDATE log_detective_investigations SET status = 'ready', analysis = %(analysis)s,
               findings = %(findings)s WHERE org_id = %(org)s AND id = %(id)s AND status = 'analysing'""",
            id=investigation_id, analysis=Jsonb(dict(analysis)), findings=len(analysis["findings"]),
        )

    async def save_failure(self, investigation_id: UUID, error: str) -> bool:
        return await self._changed(
            """UPDATE log_detective_investigations SET status = 'failed', error = %(error)s
               WHERE org_id = %(org)s AND id = %(id)s AND status = 'analysing'""",
            id=investigation_id, error=error,
        )

    async def start_ai(self, investigation_id: UUID) -> int | None:
        row = await self._one(
            """UPDATE log_detective_investigations SET ai_status = 'working', ai_run = ai_run + 1, ai_error = NULL
               WHERE org_id = %(org)s AND id = %(id)s AND status = 'ready' AND ai_status <> 'working'
               RETURNING ai_run""",
            id=investigation_id,
        )
        return row["ai_run"] if row else None

    async def save_hypotheses(self, investigation_id: UUID, run: int, hypotheses: Mapping[str, Any]) -> bool:
        return await self._changed(
            """UPDATE log_detective_investigations SET ai_status = 'ready', hypotheses = %(hypotheses)s
               WHERE org_id = %(org)s AND id = %(id)s AND ai_run = %(run)s AND ai_status = 'working'""",
            id=investigation_id, run=run, hypotheses=Jsonb(dict(hypotheses)),
        )

    async def save_ai_failure(self, investigation_id: UUID, run: int, error: str) -> bool:
        return await self._changed(
            """UPDATE log_detective_investigations SET ai_status = 'failed', ai_error = %(error)s
               WHERE org_id = %(org)s AND id = %(id)s AND ai_run = %(run)s AND ai_status = 'working'""",
            id=investigation_id, run=run, error=error,
        )

    async def save_notes(self, investigation_id: UUID, revision: int, notes: str, actor: str) -> bool:
        return await self._changed(
            """UPDATE log_detective_investigations SET notes = %(notes)s, notes_by = %(actor)s, revision = revision + 1
               WHERE org_id = %(org)s AND id = %(id)s AND revision = %(revision)s""",
            id=investigation_id, revision=revision, notes=notes, actor=actor,
        )


def _info(row: Row) -> InvestigationInfo:
    values: Row = row | {"status": Status(row["status"])}
    return InvestigationInfo(**values)


@dataclass(frozen=True)
class InvestigationSession:
    store: PostgresInvestigations
    jobs: PostgresJobs


class PostgresInvestigationUnits:
    def __init__(self, database: Database):
        self._database = database

    @asynccontextmanager
    async def __call__(self, org_id: UUID) -> AsyncIterator[InvestigationSession]:
        async with self._database.transaction(org_id) as connection:
            yield InvestigationSession(PostgresInvestigations(connection, org_id), PostgresJobs(connection))
