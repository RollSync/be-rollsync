# Changing holds through the API: adding rolls, releasing some or all (the
# hold closes when empty), admins changing when a hold ends, stale screens,
# a roll in an expired hold being held again at once, and two people acting
# on the same rolls or hold at the same moment.

import asyncio
import json
from typing import Any

import pytest
from httpx import AsyncClient

from tests.api.test_route_rolls import ROWS, fieldErrors, receive, roll, rollIds
from tests.support.accounts import DbProbe
from tests.support.holds import (
    addRolls,
    change,
    createHold,
    expireNow,
    hold,
    inDays,
    listHolds,
    madeHold,
    release,
)


@pytest.fixture
async def stock(staffClient: AsyncClient, masters: dict[str, int], db: DbProbe) -> dict[str, int]:
    await receive(staffClient, masters["mill"], *ROWS)
    return await rollIds(db)


# The audit changes recorded for an action, oldest first.
async def changesOf(db: DbProbe, action: str) -> list[Any]:
    rows = await db.fetch("SELECT changes FROM audit_log WHERE action = $1 ORDER BY id", action)
    return [json.loads(row["changes"]) for row in rows]


async def testRollsCanBeAddedToAnActiveHold(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int], db: DbProbe
) -> None:
    made = await madeHold(staffClient, customers["prime"], [stock["S 1"]])
    response = await addRolls(staffClient, made["id"], [stock["S 3"]])
    assert response.status_code == 200, response.text
    grown = response.json()["data"]
    assert ([item["rollNo"] for item in grown["rolls"]], grown["version"]) == (["S 1", "S 3"], 2)
    again = await addRolls(staffClient, made["id"], [stock["S 1"]])
    assert again.status_code == 409
    assert again.json()["data"]["rolls"][0]["reason"] == "Already in this hold"
    stale = await addRolls(staffClient, made["id"], [stock["S 2"]], version=1)
    assert (stale.status_code, stale.json()["data"]) == (409, {"version": 2})
    assert await db.fetchval("SELECT status FROM rolls WHERE id = $1", stock["S 2"]) == "available"
    assert await changesOf(db, "hold.add_rolls") == [{"rolls": {"old": 1, "new": 2}}]


async def testReleasingSomeKeepsTheHoldAndReleasingTheRestClosesIt(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int], db: DbProbe
) -> None:
    made = await madeHold(staffClient, customers["prime"], [stock["S 1"], stock["S 2"]])
    some = await release(staffClient, made["id"], rollIds=[stock["S 2"]], reason="Wrong width")
    assert some.status_code == 200, some.text
    left = some.json()["data"]
    assert (left["status"], left["rollCount"], left["version"]) == ("active", 1, 2)
    released = left["released"][0]
    assert (released["rollNo"], released["kind"], released["reason"]) == (
        "S 2",
        "release",
        "Wrong width",
    )
    assert released["by"]["fullName"]
    detail = await roll(staffClient, stock["S 2"])
    assert (detail["status"], detail["hold"], detail["history"][0]["kind"]) == (
        "available",
        None,
        "release",
    )
    rest = await release(staffClient, made["id"])
    closed = rest.json()["data"]
    assert (closed["status"], closed["closeReason"], closed["rollCount"]) == (
        "closed",
        "released",
        2,
    )
    assert closed["closedAt"] is not None
    assert set(closed["actions"].values()) == {False}
    statuses = await db.fetch("SELECT status FROM rolls WHERE roll_no IN ('S 1', 'S 2')")
    assert {row["status"] for row in statuses} == {"available"}
    page = await listHolds(staffClient, tab="closed")
    assert [(item["id"], item["rollCount"]) for item in page["items"]] == [(made["id"], 2)]
    assert (await listHolds(staffClient))["rollsOnHold"] == 0
    assert await changesOf(db, "hold.release") == [
        {"rolls": {"old": 2, "new": 1}},
        {"status": {"old": "active", "new": "closed"}, "rolls": {"old": 1, "new": 0}},
    ]


async def testReleaseNeedsAReasonAndRollsFromTheHold(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int]
) -> None:
    made = await madeHold(staffClient, customers["prime"], [stock["S 1"]])
    stranger = await release(staffClient, made["id"], rollIds=[stock["S 3"]])
    assert fieldErrors(stranger) == {"rollIds": "1 of these rolls isn't in this hold"}
    assert (await release(staffClient, made["id"], reason="  ")).status_code == 400
    await release(staffClient, made["id"])
    closed = await release(staffClient, made["id"])
    assert (closed.status_code, closed.json()["message"]) == (400, "This hold is closed")


async def testOnlyAdminsChangeWhenAHoldEnds(
    staffClient: AsyncClient,
    adminClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
) -> None:
    made = await madeHold(staffClient, customers["prime"], [stock["S 1"]])
    refused = await change(staffClient, made["id"], expiresAt=inDays(2))
    assert refused.status_code == 403
    extended = await change(adminClient, made["id"], expiresAt=inDays(20))
    assert extended.status_code == 200, extended.text
    data = extended.json()["data"]
    assert data["expiryChangedBy"] is not None
    assert (data["version"], data["actions"]["changeExpiry"]) == (2, True)
    endless = await change(adminClient, made["id"], expiresAt=None)
    assert endless.json()["data"]["expiresAt"] is None
    listed = (await listHolds(staffClient))["items"][0]
    assert (listed["expiresAt"], listed["expiryChanged"]) == (None, True)
    past = await change(adminClient, made["id"], expiresAt=inDays(-1))
    assert fieldErrors(past) == {"expiresAt": "Choose a time in the future"}


async def testStaffEditTheTargetDateAndNotes(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int], db: DbProbe
) -> None:
    made = await madeHold(staffClient, customers["prime"], [stock["S 1"]])
    target = inDays(4)[:10]
    edited = await change(staffClient, made["id"], targetDispatchDate=target, notes="Truck at 9")
    data = edited.json()["data"]
    assert (data["targetDispatchDate"], data["notes"], data["version"]) == (target, "Truck at 9", 2)
    summary = await db.fetchval("SELECT summary FROM audit_log WHERE action = 'hold.update'")
    assert summary == f"Changed {made['holdNo']} for Prime Flexipack: target dispatch date, notes"
    same = await change(staffClient, made["id"], notes="Truck at 9")
    assert same.json()["data"]["version"] == 2
    cleared = await change(staffClient, made["id"], notes="", targetDispatchDate=None)
    assert (cleared.json()["data"]["notes"], cleared.json()["data"]["targetDispatchDate"]) == (
        None,
        None,
    )
    stale = await change(staffClient, made["id"], notes="x", version=1)
    assert stale.status_code == 409
    assert (await change(staffClient, made["id"])).status_code == 400


async def testARollInAnExpiredHoldCanBeHeldAgainAtOnce(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int], db: DbProbe
) -> None:
    old = await madeHold(staffClient, customers["prime"], [stock["S 1"], stock["S 2"]])
    await expireNow(db, old["id"])
    assert (await hold(staffClient, old["id"]))["actions"]["release"] is False
    due = await release(staffClient, old["id"])
    assert due.json()["message"] == "This hold has expired and is being released"
    again = await createHold(staffClient, customers["apex"], [stock["S 1"]])
    assert again.status_code == 200, again.text
    ended = await hold(staffClient, old["id"])
    assert (ended["status"], ended["closeReason"]) == ("closed", "expired")
    assert {item["kind"] for item in ended["released"]} == {"expire"}
    assert {item["by"] is None for item in ended["released"]} == {True}
    assert await db.fetchval("SELECT status FROM rolls WHERE id = $1", stock["S 2"]) == "available"
    audit = await db.fetchval("SELECT user_id FROM audit_log WHERE action = 'hold.expire'")
    assert audit is None
    assert await changesOf(db, "hold.expire") == [
        {"status": {"old": "active", "new": "closed"}, "rolls": {"old": 2, "new": 0}}
    ]
    queued = await db.fetch("SELECT kind, template FROM notification_outbox")
    assert [(row["kind"], row["template"]) for row in queued] == [("hold_expired", "hold_expired")]


async def testTwoPeopleHoldingTheSameRollOnlyOneWins(
    staffClient: AsyncClient,
    adminClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
    db: DbProbe,
) -> None:
    first, second = await asyncio.gather(
        createHold(staffClient, customers["prime"], [stock["S 1"], stock["S 2"]]),
        createHold(adminClient, customers["apex"], [stock["S 2"], stock["S 3"]]),
    )
    assert sorted([first.status_code, second.status_code]) == [200, 409]
    assert await db.fetchval("SELECT count(*) FROM holds") == 1
    assert await db.fetchval("SELECT count(*) FROM hold_items") == 2
    held = await db.fetchval("SELECT count(*) FROM roll_movements WHERE type = 'hold'")
    assert held == 2


async def testTwoPeopleChangingOneHoldOnlyOneWins(
    staffClient: AsyncClient,
    adminClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
    db: DbProbe,
) -> None:
    made = await madeHold(staffClient, customers["prime"], [stock["S 1"]])
    added, released = await asyncio.gather(
        addRolls(staffClient, made["id"], [stock["S 2"]], version=1),
        release(adminClient, made["id"], version=1),
    )
    assert sorted([added.status_code, released.status_code]) == [200, 409]
    moves = await db.fetchval("SELECT count(*) FROM roll_movements WHERE hold_id = $1", made["id"])
    assert moves == 2
    after = await hold(staffClient, made["id"])
    expected = ("active", 2) if added.status_code == 200 else ("closed", 1)
    assert (after["status"], after["rollCount"]) == expected
