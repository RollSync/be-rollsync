# The outbox end to end against a real database: queueing (channels,
# preferences, quiet hours, no duplicates) and dispatching (sent, retried,
# dead, expired, leased rows).

import json
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from app.core.config import Settings
from app.core.database import Database, transaction
from app.core.logs import getLogger
from app.dependencies.deps_common import getNotifyService
from app.dependencies.deps_notify import SendingKit, buildOutboxService, buildTemplateRenderer
from app.pkg.files.local_file_store import LocalFileStore
from app.pkg.mail.fake_mailer import FakeMailer
from app.pkg.mail.mailer import EmailMessage, MailDeliveryError, Mailer, MailReceipt
from app.services.service_notify import Notice, Recipient
from app.services.service_outbox import DispatchReport
from tests.support.accounts import DbProbe, SeededUser, UserSeed

NEW_DEVICE_PAYLOAD = {"ip": "203.0.113.9", "device": "Firefox", "at": "2026-12-21T10:50:00Z"}


# A mailer that fails with the given error, or sends like the fake one.
@dataclass
class ScriptedMailer(Mailer):
    error: MailDeliveryError | None = None
    sent: list[EmailMessage] = field(default_factory=list)

    async def send(self, message: EmailMessage) -> MailReceipt:
        if self.error is not None:
            raise self.error
        self.sent.append(message)
        return MailReceipt(providerMessageId="scripted-1")


@dataclass(frozen=True)
class Row:
    template: str = "security_new_device"
    channel: str = "email"
    status: str = "pending"
    attempts: int = 0
    dueInMinutes: int = 0
    expiresInMinutes: int | None = None


async def addRow(db: DbProbe, user: SeededUser, row: Row) -> int:
    rowId: int = await db.fetchval(
        "INSERT INTO notification_outbox (kind, channel, template, to_user_id, to_address,"
        " subject, payload, dedupe_key, status, attempts, next_attempt_at, expires_at, created_at)"
        " VALUES ('security', $1, $2, $3, $4, 'New sign-in', $5::jsonb, gen_random_uuid()::text,"
        " $6, $7, now() + make_interval(mins => $8),"
        " CASE WHEN $9::int IS NULL THEN NULL ELSE now() + make_interval(mins => $9::int) END,"
        " now() - interval '1 day') RETURNING id",
        row.channel,
        row.template,
        user.id,
        user.email,
        json.dumps(NEW_DEVICE_PAYLOAD),
        row.status,
        row.attempts,
        row.dueInMinutes,
        row.expiresInMinutes,
    )
    return rowId


async def dispatch(database: Database, mailer: Mailer) -> DispatchReport:
    kit = SendingKit(
        mailer=mailer,
        renderer=buildTemplateRenderer("Asia/Kolkata"),
        fileStore=LocalFileStore(Path(tempfile.gettempdir()) / "rollsync-outbox-test", 1024),
        appUrl="https://rollsync.example",
        logger=getLogger("test.outbox"),
    )
    async with database.sessionFactory() as session:
        return await buildOutboxService(session, kit).dispatchDue()


async def outboxRow(db: DbProbe, rowId: int) -> Any:
    rows = await db.fetch("SELECT * FROM notification_outbox WHERE id = $1", rowId)
    return rows[0]


@pytest.fixture
async def user(db: DbProbe) -> SeededUser:
    return await db.addUser(UserSeed(email="person@example.com", role="staff"))


async def testADueEmailIsRenderedAndSent(database: Database, db: DbProbe, user: SeededUser) -> None:
    await db.execute(
        "UPDATE app_settings SET value = '\"RollSync <alerts@rollsync.example>\"'"
        " WHERE key = 'email_from'"
    )
    rowId = await addRow(db, user, Row())
    mailer = FakeMailer()
    report = await dispatch(database, mailer)
    assert report == DispatchReport(expired=0, sent=1, retrying=0, dead=0)
    [email] = mailer.sent
    assert (email.sender, email.to, email.subject) == (
        "RollSync <alerts@rollsync.example>",
        "person@example.com",
        "New sign-in",
    )
    assert "203.0.113.9" in email.text
    assert "https://rollsync.example/account" in email.html
    row = await outboxRow(db, rowId)
    assert (row["status"], row["attempts"], row["provider_msg_id"]) == ("sent", 1, "fake-1")
    assert row["sent_at"] is not None


async def testATemporaryFailureIsRetriedAfterAMinute(
    database: Database, db: DbProbe, user: SeededUser
) -> None:
    rowId = await addRow(db, user, Row())
    report = await dispatch(database, ScriptedMailer(MailDeliveryError("busy", permanent=False)))
    assert report.retrying == 1
    row = await outboxRow(db, rowId)
    assert (row["status"], row["attempts"], row["last_error"]) == ("pending", 1, "busy")
    wait = row["next_attempt_at"] - datetime.now(UTC)
    assert timedelta(seconds=50) < wait <= timedelta(minutes=1)


async def testTheEighthFailureIsDead(database: Database, db: DbProbe, user: SeededUser) -> None:
    rowId = await addRow(db, user, Row(attempts=7))
    await dispatch(database, ScriptedMailer(MailDeliveryError("busy", permanent=False)))
    row = await outboxRow(db, rowId)
    assert (row["status"], row["attempts"]) == ("dead", 8)


@pytest.mark.parametrize(
    ("row", "reason"),
    [
        (Row(template="no_such_template"), "Template no_such_template"),
        (Row(channel="whatsapp"), "No sender for channel whatsapp"),
        (Row(status="sending", attempts=8, dueInMinutes=-1), "Gave up"),
    ],
)
async def testMessagesThatCanNeverGoAreDeadAtOnce(
    database: Database, db: DbProbe, user: SeededUser, row: Row, reason: str
) -> None:
    rowId = await addRow(db, user, row)
    mailer = FakeMailer()
    await dispatch(database, mailer)
    stored = await outboxRow(db, rowId)
    assert stored["status"] == "dead"
    assert stored["last_error"].startswith(reason)
    assert mailer.sent == []


async def testARejectedAddressIsDeadAtOnce(
    database: Database, db: DbProbe, user: SeededUser
) -> None:
    rowId = await addRow(db, user, Row())
    await dispatch(database, ScriptedMailer(MailDeliveryError("550 no user", permanent=True)))
    assert (await outboxRow(db, rowId))["status"] == "dead"


async def testRowsNotDueOrStillLeasedAreLeftAlone(
    database: Database, db: DbProbe, user: SeededUser
) -> None:
    later = await addRow(db, user, Row(dueInMinutes=10))
    leased = await addRow(db, user, Row(status="sending", attempts=1, dueInMinutes=3))
    report = await dispatch(database, FakeMailer())
    assert report == DispatchReport(expired=0, sent=0, retrying=0, dead=0)
    assert (await outboxRow(db, later))["status"] == "pending"
    assert (await outboxRow(db, leased))["status"] == "sending"


async def testALeaseThatRanOutIsSentAgain(
    database: Database, db: DbProbe, user: SeededUser
) -> None:
    rowId = await addRow(db, user, Row(status="sending", attempts=1, dueInMinutes=-1))
    await dispatch(database, FakeMailer())
    row = await outboxRow(db, rowId)
    assert (row["status"], row["attempts"]) == ("sent", 2)


async def testAnExpiredMessageIsNotSent(database: Database, db: DbProbe, user: SeededUser) -> None:
    rowId = await addRow(db, user, Row(expiresInMinutes=-1))
    mailer = FakeMailer()
    report = await dispatch(database, mailer)
    assert report.expired == 1
    assert (await outboxRow(db, rowId))["status"] == "expired"
    assert mailer.sent == []


# ---------------------------------------------------------------- queueing


def notice(kind: str, eventKey: str = "event:1") -> Notice:
    return Notice(
        kind=kind,
        template="security_new_device",
        subject="Subject",
        eventKey=eventKey,
        payload=NEW_DEVICE_PAYLOAD,
    )


async def queue(
    database: Database, settings: Settings, recipient: Recipient, notices: Sequence[Notice]
) -> list[int]:
    async with database.sessionFactory() as session, transaction(session):
        service = getNotifyService(session, settings)
        return [await service.queue(recipient, item) for item in notices]


async def setPref(db: DbProbe, user: SeededUser, pref: tuple[str, str, bool]) -> None:
    await db.execute(
        "INSERT INTO notification_prefs (user_id, kind, channel, enabled) VALUES ($1, $2, $3, $4)",
        user.id,
        *pref,
    )


async def testUrgentKindsGoByEmailEvenWhenTurnedOff(
    database: Database, settings: Settings, db: DbProbe, user: SeededUser
) -> None:
    await setPref(db, user, ("security", "email", False))
    recipient = Recipient(userId=user.id, email=user.email)
    assert await queue(database, settings, recipient, [notice("security")]) == [1]


async def testOtherKindsFollowTheUsersChoice(
    database: Database, settings: Settings, db: DbProbe, user: SeededUser
) -> None:
    await setPref(db, user, ("digest", "email", False))
    recipient = Recipient(userId=user.id, email=user.email)
    assert await queue(database, settings, recipient, [notice("digest")]) == [0]


async def testWhatsAppIsNotQueuedUntilItsSenderExists(
    database: Database, settings: Settings, db: DbProbe, user: SeededUser
) -> None:
    await setPref(db, user, ("security", "whatsapp", True))
    recipient = Recipient(
        userId=user.id, email=user.email, phone="+919812345678", whatsappOptedIn=True
    )
    await queue(database, settings, recipient, [notice("security")])
    channels = await db.fetch("SELECT channel, dedupe_key FROM notification_outbox")
    assert [(row["channel"], row["dedupe_key"]) for row in channels] == [
        ("email", f"event:1:user:{user.id}:email")
    ]


async def testTheSameNoticeIsQueuedOnce(
    database: Database, settings: Settings, user: SeededUser
) -> None:
    recipient = Recipient(userId=user.id, email=user.email)
    sameTwice = [notice("security"), notice("security")]
    assert await queue(database, settings, recipient, sameTwice) == [1, 0]


# Quiet hours from an hour ago to an hour ahead; returns when they end.
async def quietNow(db: DbProbe, settings: Settings) -> datetime:
    local = datetime.now(ZoneInfo(settings.timezone))
    start, end = local - timedelta(hours=1), local + timedelta(hours=1)
    window = f"{start:%H:%M}-{end:%H:%M}"
    await db.execute(
        "UPDATE app_settings SET value = to_jsonb($1::text) WHERE key = 'quiet_hours'", window
    )
    return end.replace(second=0, microsecond=0)


async def testQuietHoursHoldBackOnlyNonUrgentKinds(
    database: Database, settings: Settings, db: DbProbe, user: SeededUser
) -> None:
    end = await quietNow(db, settings)
    recipient = Recipient(userId=user.id, email=user.email)
    await queue(database, settings, recipient, [notice("low_stock", "d"), notice("security", "s")])
    rows = await db.fetch("SELECT kind, next_attempt_at FROM notification_outbox ORDER BY kind")
    held, urgent = rows[0]["next_attempt_at"], rows[1]["next_attempt_at"]
    assert held == end
    assert urgent <= datetime.now(UTC)


async def testANoticeUselessByTheEndOfQuietHoursGoesAtOnce(
    database: Database, settings: Settings, db: DbProbe, user: SeededUser
) -> None:
    end = await quietNow(db, settings)
    recipient = Recipient(userId=user.id, email=user.email)
    soon = replace(notice("low_stock", "soon"), expiresAt=end - timedelta(minutes=30))
    later = replace(notice("low_stock", "later"), expiresAt=end + timedelta(hours=3))
    await queue(database, settings, recipient, [soon, later])
    rows = await db.fetch(
        "SELECT dedupe_key, next_attempt_at FROM notification_outbox ORDER BY next_attempt_at"
    )
    assert rows[0]["next_attempt_at"] <= datetime.now(UTC)
    assert "soon" in rows[0]["dedupe_key"]
    assert rows[1]["next_attempt_at"] == end
