# Low-stock levels through the API and the hourly checks against a real
# database: levels by spec (admin only to change), free stock and state, the
# low-stock alert sent once and closed only past the recovery margin, and the
# integrity check (clean after normal use, urgent to admins when not).

from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient, Response

from app.core.config import Settings
from app.core.database import Database
from app.dependencies.deps_alerts import buildStockAlertService
from app.services.service_stock_alerts import LowStockRun
from tests.api.test_route_rolls import ROWS, receive, rollIds, writeOff
from tests.support.accounts import DbProbe
from tests.support.dispatch import madeDispatch
from tests.support.holds import madeHold, release

LEVELS = "/api/v1/stock-levels"


@pytest.fixture
async def stock(staffClient: AsyncClient, masters: dict[str, int], db: DbProbe) -> dict[str, int]:
    await receive(staffClient, masters["mill"], *ROWS)
    return await rollIds(db)


async def levels(client: AsyncClient) -> dict[str, Any]:
    response = await client.get(LEVELS)
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


async def create(client: AsyncClient, **body: Any) -> Response:
    return await client.post(LEVELS, json=body)


async def checkLow(database: Database, settings: Settings) -> LowStockRun:
    async with database.sessionFactory() as session:
        return await buildStockAlertService(session, settings).checkLowStock()


async def checkIntegrity(database: Database, settings: Settings) -> int:
    async with database.sessionFactory() as session:
        return await buildStockAlertService(session, settings).checkIntegrity()


async def mails(db: DbProbe, kind: str) -> list[str]:
    rows = await db.fetch(
        "SELECT to_address FROM notification_outbox WHERE kind = $1 ORDER BY id", kind
    )
    return [row["to_address"] for row in rows]


async def testAdminsSetLevelsAndEveryoneSeesThem(
    adminClient: AsyncClient,
    staffClient: AsyncClient,
    viewerClient: AsyncClient,
    stock: dict[str, int],
) -> None:
    made = await create(adminClient, film="BOPP", micron="20", minKg="1500")
    assert made.status_code == 200, made.text
    level = made.json()["data"]
    assert (level["state"], level["freeRolls"]) == ("low", 2)
    assert Decimal(level["freeKg"]) == Decimal("1010.5")
    assert (await create(adminClient, film="BOPP", micron="20", minRolls=1)).status_code == 409
    assert (await create(adminClient, film="PET")).status_code == 400
    assert (await create(staffClient, film="PET", minRolls=1)).status_code == 403
    listed = await levels(viewerClient)
    assert (listed["total"], listed["low"], listed["ok"], listed["canManage"]) == (1, 1, 0, False)
    assert Decimal(listed["recoverMarginPct"]) == 10
    changed = await adminClient.patch(
        f"{LEVELS}/{level['id']}", json={"version": level["version"], "minKg": "1000"}
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["data"]["state"] == "ok"
    stale = await adminClient.patch(
        f"{LEVELS}/{level['id']}", json={"version": level["version"], "minKg": "900"}
    )
    assert stale.status_code == 409
    removed = await adminClient.delete(f"{LEVELS}/{level['id']}")
    assert removed.status_code == 200
    assert (await levels(adminClient))["total"] == 0


async def testTheLowAlertIsSentOnceAndClosesPastTheMargin(
    adminClient: AsyncClient,
    staffClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
    viewer: Any,
    database: Database,
    settings: Settings,
    db: DbProbe,
) -> None:
    made = await create(adminClient, film="BOPP", minRolls=2)
    levelId = made.json()["data"]["id"]
    assert await checkLow(database, settings) == LowStockRun(opened=0, closed=0)
    held = await madeHold(staffClient, customers["prime"], [stock["S 1"]])
    assert await checkLow(database, settings) == LowStockRun(opened=1, closed=0)
    assert await checkLow(database, settings) == LowStockRun(opened=0, closed=0)
    assert sorted(await mails(db, "low_stock")) == [
        "admin@example.com",
        "staff@example.com",
        "viewer@example.com",
    ]
    level = (await levels(adminClient))["items"][0]
    assert (level["id"], level["state"]) == (levelId, "low")
    assert level["lowSince"] is not None
    attention = (await staffClient.get("/api/v1/overview/attention")).json()["data"]
    assert [item["kind"] for item in attention["items"]] == ["low_stock"]
    await db.execute("UPDATE stock_levels SET min_rolls = 1 WHERE id = $1", levelId)
    assert await checkLow(database, settings) == LowStockRun(opened=0, closed=0)
    assert (await release(staffClient, held["id"], rollIds=[stock["S 1"]])).status_code == 200
    assert await checkLow(database, settings) == LowStockRun(opened=0, closed=1)


async def testTheIntegrityCheckIsCleanAfterNormalUseAndTellsAdminsWhenNot(
    adminClient: AsyncClient,
    staffClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
    database: Database,
    settings: Settings,
    db: DbProbe,
) -> None:
    await madeHold(staffClient, customers["prime"], [stock["S 1"]])
    await madeDispatch(staffClient, customers["apex"], [stock["S 2"]])
    assert (await writeOff(adminClient, stock["S 3"], reason="Damaged")).status_code == 200
    assert await checkIntegrity(database, settings) == 0
    await db.execute("UPDATE rolls SET status = 'available' WHERE id = $1", stock["S 1"])
    assert await checkIntegrity(database, settings) == 1
    assert await checkIntegrity(database, settings) == 1
    assert await mails(db, "integrity") == ["admin@example.com"]
    attention = (await adminClient.get("/api/v1/overview/attention")).json()["data"]
    assert "integrity" in [item["kind"] for item in attention["items"]]
    await db.execute("UPDATE rolls SET status = 'on_hold' WHERE id = $1", stock["S 1"])
    assert await checkIntegrity(database, settings) == 0
    stillOpen = await db.fetchval(
        "SELECT count(*) FROM alerts WHERE kind = 'integrity' AND state = 'open'"
    )
    assert stillOpen == 0
