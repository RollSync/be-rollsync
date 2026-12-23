# My email alerts: each role sees the kinds meant for it, urgent kinds stay
# emailed, choices are saved, and the test email is queued at most once a minute.

from typing import Any

import pytest
from httpx import AsyncClient

from tests.support.accounts import DbProbe, SeededUser

PREFS = "/api/v1/me/notifications"
TEST_EMAIL = f"{PREFS}/test"
NON_ADMIN_KINDS = {"digest", "hold_expired", "hold_expiring", "low_stock", "security"}


def kindsOf(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {kind["kind"]: kind for kind in body["data"]["kinds"]}


def emailChoice(kind: dict[str, Any]) -> dict[str, Any]:
    choices: list[dict[str, Any]] = kind["choices"]
    [choice] = choices
    assert choice["channel"] == "email"
    return choice


async def testAdminsSeeEveryKindTheyCanChoose(adminClient: AsyncClient, admin: SeededUser) -> None:
    body = (await adminClient.get(PREFS)).json()
    kinds = kindsOf(body)
    assert {"dispatch_review", "integrity", "security", "digest", "low_stock"} <= set(kinds)
    assert not {"offer", "test"} & set(kinds)
    data = body["data"]
    assert (data["to"], data["channels"]) == (admin.email, ["email"])
    assert (data["digestTime"], data["digestEnabled"]) == ("08:00", True)
    assert data["quietHours"] == "21:00-07:00"
    assert data["sender"] == "RollSync <no-reply@example.com>"
    assert emailChoice(kinds["security"]) == {"channel": "email", "enabled": True, "locked": True}
    expired = emailChoice(kinds["hold_expired"])
    assert (expired["enabled"], expired["locked"]) == (True, False)


async def testStaffDontSeeAdminOnlyKinds(staffClient: AsyncClient) -> None:
    assert set(kindsOf((await staffClient.get(PREFS)).json())) == NON_ADMIN_KINDS


async def testViewersDontSeeAdminOnlyKinds(viewerClient: AsyncClient) -> None:
    assert set(kindsOf((await viewerClient.get(PREFS)).json())) == NON_ADMIN_KINDS


async def testChoicesAreSavedAndReturned(staffClient: AsyncClient, db: DbProbe) -> None:
    change = {"choices": [{"kind": "hold_expired", "channel": "email", "enabled": False}]}
    response = await staffClient.put(PREFS, json=change)
    assert response.status_code == 200, response.text
    assert emailChoice(kindsOf(response.json())["hold_expired"])["enabled"] is False
    again = {"choices": [{"kind": "hold_expired", "channel": "email", "enabled": True}]}
    await staffClient.put(PREFS, json=again)
    saved = await db.fetch("SELECT kind, channel, enabled FROM notification_prefs")
    assert [tuple(row.values()) for row in saved] == [("hold_expired", "email", True)]


@pytest.mark.parametrize(
    ("kind", "channel", "enabled", "reason"),
    [
        ("security", "email", False, "Urgent alerts are always emailed"),
        ("dispatch_review", "email", True, "Unknown alert type"),
        ("offer", "email", True, "Unknown alert type"),
        ("low_stock", "whatsapp", True, "This channel isn't available"),
    ],
)
async def testChoicesThatCantBeMadeAreRefused(
    staffClient: AsyncClient, db: DbProbe, kind: str, channel: str, enabled: bool, reason: str
) -> None:
    fine = {"kind": "low_stock", "channel": "email", "enabled": False}
    choice = {"kind": kind, "channel": channel, "enabled": enabled}
    response = await staffClient.put(PREFS, json={"choices": [fine, choice]})
    assert response.status_code == 400
    assert response.json()["data"]["errors"] == [{"field": "choices.1", "reason": reason}]
    assert await db.fetchval("SELECT count(*) FROM notification_prefs") == 0


async def testTheSameChoiceTwiceIsRefused(staffClient: AsyncClient) -> None:
    choice = {"kind": "low_stock", "channel": "email", "enabled": False}
    response = await staffClient.put(PREFS, json={"choices": [choice, choice]})
    assert response.status_code == 400
    assert response.json()["data"]["errors"][0]["field"] == "choices.1"


async def testATestEmailIsQueuedOnceAMinute(
    viewerClient: AsyncClient, viewer: SeededUser, db: DbProbe
) -> None:
    first = await viewerClient.post(TEST_EMAIL)
    assert (first.status_code, first.json()["data"]) == (200, {"to": viewer.email})
    second = await viewerClient.post(TEST_EMAIL)
    if second.status_code == 200:
        # the first call was in the last moment of a minute; this is the next minute's
        second = await viewerClient.post(TEST_EMAIL)
    assert second.status_code == 429
    assert 0 < second.json()["data"]["retryAfterSeconds"] <= 60
    rows = await db.fetch(
        "SELECT kind, template, to_address, next_attempt_at <= now() AS due"
        " FROM notification_outbox"
    )
    assert {tuple(row.values()) for row in rows} >= {("test", "test_email", viewer.email, True)}
    assert {row["kind"] for row in rows} == {"test"}


async def testSignedOutUsersCantReadPrefs(client: AsyncClient) -> None:
    assert (await client.get(PREFS)).status_code == 401
