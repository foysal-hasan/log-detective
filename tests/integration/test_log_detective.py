import asyncio
from typing import Any

import httpx
import pytest

from foundation.domain.errors import Unavailable
from foundation.domain.plans import PLANS
from foundation.infrastructure.jobs import MAX_ATTEMPTS
from products.log_detective.application import investigations
from tests.conftest import World

pytestmark = [pytest.mark.anyio, pytest.mark.integration]
BASE = "/api/v1/log-detective"
LOG = "2026-05-12 14:00:00 INFO start\n2026-05-12 14:00:01 ERROR <b>disk</b> full on /dev/sda password=hunter2"


def answer(line: int, quote: str) -> dict[str, Any]:
    return {"missing_information": ["The deploy log"], "hypotheses": [{
        "cause": "Pool too small", "mechanism": "m", "confidence": "high", "would_disprove": "d", "next_check": "n",
        "evidence": [{"line": line, "quote": quote}]}]}


async def add(world: World, client: httpx.AsyncClient, text: str = LOG) -> dict[str, Any]:
    response = await client.post(f"{BASE}/investigations", json={"name": "x", "text": text})
    assert response.status_code == 202 and response.json()["status"] == "analysing", response.text
    await world.work()
    return (await client.get(f"{BASE}/investigations/{response.json()['id']}")).json()


async def test_from_log_to_checked_hypothesis(world: World) -> None:
    client = await world.sign_up("sam@example.com")
    key = (await client.post(f"{BASE}/investigations/example")).json()["id"]
    url = f"{BASE}/investigations/{key}"
    assert (await client.post(f"{url}/hypotheses")).status_code == 409
    await world.work()
    found = (await client.get(url)).json()
    assert (found["status"], found["lines"], found["analysis"]["onset"]["line"]) == ("ready", 2066, 768)
    assert (await client.get(f"{BASE}/investigations")).json()[0]["findings"] == len(found["analysis"]["findings"])
    page = (await client.get(f"{url}/lines?start=199&count=300")).json()
    assert page["total"] == 2066 and len(page["lines"]) == 300
    change = (await client.get(f"{url}/lines?start=724&count=1")).json()["lines"]
    assert "db.pool.max changed from 20 to 5" in change[0]
    assert (await client.get(f"{url}/lines?start=3000")).json()["lines"] == []
    world.model.answers = [answer(724, "db.pool.max changed from 20 to 5")]
    assert (await client.post(f"{url}/hypotheses")).json()["ai_status"] == "working"
    assert (await client.post(f"{url}/hypotheses")).status_code == 409
    await world.work()
    after = (await client.get(url)).json()
    assert after["ai_status"] == "ready" and after["hypotheses"]["hypotheses"][0]["status"] == "supported"
    assert (await client.delete(url)).status_code == 204 and (await client.get(url)).status_code == 404


async def test_invented_evidence_is_shown_as_rejected(world: World) -> None:
    client = await world.sign_up("sam@example.com")
    url = f"{BASE}/investigations/{(await add(world, client))['id']}"
    world.model.answers = [answer(2, "network cable unplugged")]
    await client.post(f"{url}/hypotheses")
    await world.work()
    result = (await client.get(url)).json()["hypotheses"]["hypotheses"][0]
    assert result["status"] == "unsupported" and result["confidence"] == "low" and result["rejected_evidence"]


async def test_secrets_are_neither_saved_nor_sent(world: World) -> None:
    client = await world.sign_up("sam@example.com")
    saved = await add(world, client)
    assert saved["redacted"] == 1
    world.model.answers = [answer(2, "disk full")]
    await client.post(f"{BASE}/investigations/{saved['id']}/hypotheses")
    await world.work()
    assert "hunter2" not in world.model.prompts[0]
    async with world.services.database.transaction() as db:
        org = (await (await db.execute("SELECT id FROM organizations")).fetchone())["id"]
    async with world.services.database.transaction(org) as db:
        for table in ("log_detective_investigations", "log_detective_pages"):
            assert "hunter2" not in str(await (await db.execute(f"SELECT * FROM {table}")).fetchall())


async def test_without_ai_the_analysis_works_and_old_hypotheses_stay(world: World) -> None:
    client = await world.sign_up("sam@example.com")
    saved = await add(world, client)
    assert saved["analysis"]["findings"][0]["kind"] == "error"
    url = f"{BASE}/investigations/{saved['id']}"
    for answers, message in (([], "not switched on"), ([answer(2, "disk"), Unavailable("The AI is busy.")], "busy")):
        world.model.answers = list(answers)
        for _ in answers or [None]:
            await client.post(f"{url}/hypotheses")
            await world.work()
        after = (await client.get(url)).json()
        assert after["ai_status"] == "failed" and message in after["ai_error"]
    assert after["hypotheses"]["hypotheses"]


async def test_files_and_unusable_input(world: World) -> None:
    client = await world.sign_up("sam@example.com")

    async def upload(data: bytes) -> httpx.Response:
        return await client.post(f"{BASE}/investigations/files", files={"file": ("a.log", data)})

    assert (await upload(LOG.encode() + b"\xff")).json()["name"] == "a.log"
    assert (await upload(b"\x1f\x8b\x00\x00")).status_code == 422 and (await upload(b" ")).status_code == 422
    assert (await upload(b"x" * 5_300_000)).status_code == 413
    assert (await upload(b"x\n" * 200_001)).status_code == 422
    assert (await client.post(f"{BASE}/investigations", json={"text": ""})).status_code == 422
    assert (await client.post(f"{BASE}/investigations", json={"text": "a\x00b"})).status_code == 202


async def test_two_people_cannot_overwrite_each_others_notes(world: World) -> None:
    client = await world.sign_up("sam@example.com")
    url = f"{BASE}/investigations/{(await add(world, client))['id']}/notes"
    bodies = [{"notes": f"note {i}", "revision": 0} for i in range(3)]
    answers = await asyncio.gather(*(client.put(url, json=b) for b in bodies))
    assert sorted(r.status_code for r in answers) == [200, 409, 409]
    saved = await client.put(url, json={"notes": "password=hunter2", "revision": 1})
    assert saved.json()["notes"] == "password=[removed: secret]" and saved.json()["notes_by"] == "sam@example.com"


async def test_customers_cannot_reach_each_other(world: World) -> None:
    ann, bob = await world.sign_up("ann@example.com"), await world.sign_up("bob@example.com")
    url = f"{BASE}/investigations/{(await add(world, ann))['id']}"
    attempts = [
        bob.get(url), bob.get(f"{url}/lines"), bob.delete(url), bob.post(f"{url}/hypotheses"),
        bob.put(f"{url}/notes", json={"notes": "", "revision": 0}),
    ]
    assert [r.status_code for r in await asyncio.gather(*attempts)] == [404] * len(attempts)
    assert (await bob.get(f"{BASE}/investigations")).json() == []


async def test_the_database_itself_separates_customers(world: World) -> None:
    await add(world, await world.sign_up("sam@example.com"))
    tables = ("log_detective_investigations", "log_detective_pages")
    async with world.services.database.transaction() as db:
        for table in tables:
            assert (await (await db.execute(f"SELECT count(*) AS n FROM {table}")).fetchone())["n"] == 0
        org = (await (await db.execute("SELECT id FROM organizations")).fetchone())["id"]
    async with world.services.database.transaction(org) as db:
        for table in tables:
            assert (await (await db.execute(f"SELECT count(*) AS n FROM {table}")).fetchone())["n"] == 1


async def test_paging_and_plan_limit(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    client = await world.sign_up("sam@example.com")
    monkeypatch.setitem(PLANS, "free", PLANS["free"].__class__(**{**vars(PLANS["free"]), "storage_items": 3}))
    monkeypatch.setattr(investigations, "STORAGE_ITEM", 10)
    answers = await asyncio.gather(*(
        client.post(f"{BASE}/investigations", json={"name": str(i), "text": "x" * 9}) for i in range(5)
    ))
    assert sorted(r.status_code for r in answers) == [202, 202, 202, 402, 402]
    first = (await client.get(f"{BASE}/investigations?limit=2")).json()
    rest = (await client.get(f"{BASE}/investigations?limit=2&before={first[-1]['id']}")).json()
    assert len({r["id"] for r in first + rest}) == 3 and len(rest) == 1


async def test_a_stale_job_changes_nothing_and_a_failing_one_is_reported(world: World) -> None:
    client = await world.sign_up("sam@example.com")
    url = f"{BASE}/investigations/{(await add(world, client))['id']}"
    world.model.answers = [RuntimeError("bug")] * MAX_ATTEMPTS
    await client.post(f"{url}/hypotheses")
    for _ in range(MAX_ATTEMPTS):
        assert await world.worker.run_one()
        async with world.services.database.transaction() as db:
            await db.execute("UPDATE jobs SET run_at = now() WHERE failed_at IS NULL")
    assert "app failed" in (await client.get(url)).json()["ai_error"]
    world.model.answers = [answer(2, "disk full on /dev/sda")]
    async with world.services.database.transaction() as db:
        await db.execute("UPDATE jobs SET failed_at = NULL, run_at = now(), attempts = 0")
    await world.work()
    assert (await client.get(url)).json()["hypotheses"] is None and len(world.model.prompts) == MAX_ATTEMPTS
