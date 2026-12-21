# The nightly clean-up deletes only rows that are no longer useful.

import os
from datetime import timedelta

from app.core.database import Database
from app.dependencies.deps_notify import buildCleanupService
from app.services.service_cleanup import CleanupReport
from tests.support.accounts import DbProbe, SeededUser, UserSeed


async def addSession(db: DbProbe, user: SeededUser, ages: tuple[str, timedelta]) -> int:
    state, lastSeen = ages
    rowId: int = await db.fetchval(
        "INSERT INTO sessions (user_id, token_hash, mfa_state, mfa_verified_at, created_at,"
        " last_seen_at, expires_at) VALUES ($1, $2, $3,"
        " CASE WHEN $3 = 'verified' THEN now() - $4::interval END,"
        " now() - $4::interval, now() - $4::interval,"
        " now() - $4::interval + interval '7 days') RETURNING id",
        user.id,
        os.urandom(32),
        state,
        lastSeen,
    )
    return rowId


async def addFailure(db: DbProbe, email: str, ages: tuple[timedelta, timedelta | None]) -> None:
    lastFailed, lockedFor = ages
    await db.execute(
        "INSERT INTO login_failures (email, ip, failures, last_failed_at, locked_until)"
        " VALUES ($1, '203.0.113.9', 5, now() - $2::interval,"
        " now() + $3::interval)",
        email,
        lastFailed,
        lockedFor,
    )


async def addMessage(db: DbProbe, status: str, age: timedelta) -> None:
    await db.execute(
        "INSERT INTO notification_outbox (kind, template, to_address, subject, payload,"
        " dedupe_key, status, created_at, sent_at, last_error) VALUES ('security', 't',"
        " 'a@example.com', 's', '{}', gen_random_uuid()::text, $1, now() - $2::interval,"
        " CASE WHEN $1 = 'sent' THEN now() - $2::interval END,"
        " CASE WHEN $1 = 'dead' THEN 'gave up' END)",
        status,
        age,
    )


async def testCleanupDeletesOnlyStaleRows(database: Database, db: DbProbe) -> None:
    user = await db.addUser(UserSeed(email="person@example.com", role="staff"))
    await addSession(db, user, ("verified", timedelta(days=91)))
    await addSession(db, user, ("pending", timedelta(hours=25)))
    keptSessions = [
        await addSession(db, user, ("verified", timedelta(days=89))),
        await addSession(db, user, ("pending", timedelta(hours=1))),
    ]
    await addFailure(db, "quiet@example.com", (timedelta(days=2), None))
    await addFailure(db, "locked@example.com", (timedelta(days=2), timedelta(minutes=10)))
    await addFailure(db, "recent@example.com", (timedelta(hours=1), None))
    for status, age in [("sent", timedelta(days=91)), ("expired", timedelta(days=91))]:
        await addMessage(db, status, age)
    for status, age in [
        ("dead", timedelta(days=200)),
        ("sent", timedelta(days=10)),
        ("pending", timedelta(days=91)),
    ]:
        await addMessage(db, status, age)

    async with database.sessionFactory() as session:
        report = await buildCleanupService(session).run()

    assert report == CleanupReport(sessions=2, loginFailures=1, outbox=2)
    sessions = await db.fetch("SELECT id FROM sessions ORDER BY id")
    assert [row["id"] for row in sessions] == keptSessions
    failures = await db.fetch("SELECT email FROM login_failures ORDER BY email")
    assert [row["email"] for row in failures] == ["locked@example.com", "recent@example.com"]
    statuses = await db.fetch("SELECT status FROM notification_outbox ORDER BY status")
    assert [row["status"] for row in statuses] == ["dead", "pending", "sent"]
