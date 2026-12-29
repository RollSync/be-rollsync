# The hold jobs against a real database: holdExpiry ends only holds past
# their time (rolls back to stock, by the system, recorded and told), and
# holdWarnings warns once per hold and expiry, to whoever made the hold or to
# the admins when that person is no longer active.

import pytest
from httpx import AsyncClient

from app.core.config import Settings
from app.core.database import Database
from app.dependencies.deps_holds import buildHoldExpiryService
from tests.api.test_route_rolls import ROWS, receive, rollIds
from tests.support.accounts import DbProbe, SeededUser
from tests.support.holds import change, createHold, expireNow, madeHold


@pytest.fixture
async def stock(staffClient: AsyncClient, masters: dict[str, int], db: DbProbe) -> dict[str, int]:
    await receive(staffClient, masters["mill"], *ROWS)
    return await rollIds(db)


async def expireDue(database: Database, settings: Settings) -> int:
    async with database.sessionFactory() as session:
        return await buildHoldExpiryService(session, settings).expireDue()


async def warn(database: Database, settings: Settings) -> int:
    async with database.sessionFactory() as session:
        return await buildHoldExpiryService(session, settings).warnEndingSoon()


async def outbox(db: DbProbe) -> list[tuple[str, str]]:
    rows = await db.fetch("SELECT kind, to_address FROM notification_outbox ORDER BY id")
    return [(row["kind"], row["to_address"]) for row in rows]


async def testExpiryEndsOnlyHoldsPastTheirTime(
    staffClient: AsyncClient,
    adminClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
    staff: SeededUser,
    database: Database,
    settings: Settings,
    db: DbProbe,
) -> None:
    due = await madeHold(staffClient, customers["prime"], [stock["S 1"], stock["S 2"]])
    later = await madeHold(staffClient, customers["apex"], [stock["S 3"]])
    await expireNow(db, due["id"])
    assert await expireDue(database, settings) == 1
    assert await expireDue(database, settings) == 0
    holds = await db.fetch("SELECT id, status, close_reason FROM holds ORDER BY id")
    assert [(row["status"], row["close_reason"]) for row in holds] == [
        ("closed", "expired"),
        ("active", None),
    ]
    statuses = await db.fetch("SELECT roll_no, status FROM rolls ORDER BY roll_no")
    assert [row["status"] for row in statuses] == ["available", "available", "on_hold"]
    moves = await db.fetch(
        "SELECT user_id, reason FROM roll_movements WHERE type = 'expire' AND hold_id = $1",
        due["id"],
    )
    assert [(move["user_id"], move["reason"]) for move in moves] == [
        (None, "The hold expired"),
        (None, "The hold expired"),
    ]
    entry = await db.fetchval("SELECT summary FROM audit_log WHERE action = 'hold.expire'")
    assert entry == f"{due['holdNo']} for Prime Flexipack expired; 2 rolls went back to stock"
    assert await outbox(db) == [("hold_expired", staff.email)]
    assert later["id"] != due["id"]


async def testAnInactiveCreatorsHoldTellsTheAdmins(
    staffClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
    staff: SeededUser,
    admin: SeededUser,
    database: Database,
    settings: Settings,
    db: DbProbe,
) -> None:
    made = await madeHold(staffClient, customers["prime"], [stock["S 1"]])
    await db.execute("UPDATE users SET is_active = false WHERE id = $1", staff.id)
    await expireNow(db, made["id"])
    await expireDue(database, settings)
    assert await outbox(db) == [("hold_expired", admin.email)]


async def testEndingSoonIsSentOncePerExpiry(
    staffClient: AsyncClient,
    adminClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
    staff: SeededUser,
    database: Database,
    settings: Settings,
    db: DbProbe,
) -> None:
    soon = await madeHold(staffClient, customers["prime"], [stock["S 1"]])
    await madeHold(staffClient, customers["apex"], [stock["S 2"]])
    endless = await createHold(adminClient, customers["apex"], [stock["S 3"]], expiresAt=None)
    assert endless.status_code == 200
    await db.execute(
        "UPDATE holds SET expires_at = now() + interval '1 hour' WHERE id = $1", soon["id"]
    )
    assert await warn(database, settings) == 1
    assert await warn(database, settings) == 0
    assert await outbox(db) == [("hold_expiring", staff.email)]
    useless = await db.fetchval(
        "SELECT o.expires_at = h.expires_at FROM notification_outbox o, holds h"
        " WHERE o.kind = 'hold_expiring' AND h.id = $1",
        soon["id"],
    )
    assert useless is True
    alerts = await db.fetch("SELECT kind, subject_key, state FROM alerts")
    assert [tuple(alert) for alert in alerts] == [("hold_expiring", f"hold:{soon['id']}", "open")]
    moved = await change(adminClient, soon["id"], expiresAt=None)
    assert moved.status_code == 200
    assert await db.fetchval("SELECT state FROM alerts") == "closed"
    await db.execute(
        "UPDATE holds SET expires_at = now() + interval '2 hours' WHERE id = $1", soon["id"]
    )
    assert await warn(database, settings) == 1
    assert [kind for kind, _ in await outbox(db)] == ["hold_expiring", "hold_expiring"]


async def testWarnedHoldsDontCrowdOutTheRest(
    staffClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
    database: Database,
    settings: Settings,
    db: DbProbe,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.services.service_hold_expiry.HOLD_WARN_BATCH", 1)
    await madeHold(staffClient, customers["prime"], [stock["S 1"]])
    await madeHold(staffClient, customers["apex"], [stock["S 2"]])
    await db.execute("UPDATE holds SET expires_at = now() + interval '1 hour'")
    assert [await warn(database, settings) for _ in range(3)] == [1, 1, 0]
    assert await db.fetchval("SELECT count(*) FROM alerts WHERE state = 'open'") == 2
