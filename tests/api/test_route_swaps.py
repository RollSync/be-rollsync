# Swaps through the API: a same-spec roll scanned in place of a held one asks
# for the swap check, goes on the truck with a reason, and after Finalize waits
# for an admin (the dispatch needs review, can't be cancelled, the admins get
# an urgent email). Each decision: confirm (the held roll is released),
# both_went (it joins the dispatch), investigate (it is marked missing, then
# found). Also the idle-list job.

from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import AsyncClient

from app.core.config import Settings
from app.core.database import Database
from app.dependencies.deps_loads import buildLoadChangeService
from tests.api.test_route_rolls import ROWS, receive, roll, rollIds
from tests.support.accounts import DbProbe
from tests.support.dispatch import DISPATCHES, dispatch
from tests.support.holds import hold, madeHold
from tests.support.loads import finalize, load, madeLoad, scan, scanned

SAME_SPEC = "S 4,BOPP,Corona,20,1000,505,A-02"


@pytest.fixture
async def stock(staffClient: AsyncClient, masters: dict[str, int], db: DbProbe) -> dict[str, int]:
    await receive(staffClient, masters["mill"], *ROWS, SAME_SPEC)
    return await rollIds(db)


# Prime's hold of S 1, loaded with S 4 in its place and finalized: the dispatch.
async def swappedDispatch(
    client: AsyncClient, customers: dict[str, int], stock: dict[str, int]
) -> dict[str, Any]:
    held = await madeHold(client, customers["prime"], [stock["S 1"]])
    made = await madeLoad(client, holdId=held["id"])
    swap = {"swapForRollId": stock["S 1"], "swapReason": "not_reachable"}
    await scanned(client, made["id"], "S 4", **swap)
    done = (await finalize(client, made["id"])).json()["data"]
    return await dispatch(client, done["dispatch"]["id"])


async def resolve(client: AsyncClient, sent: dict[str, Any], resolution: str) -> Any:
    swapId = sent["swaps"][0]["id"]
    return await client.post(
        f"{DISPATCHES}/{sent['id']}/swaps/{swapId}/resolve", json={"resolution": resolution}
    )


async def testASameSpecRollAsksForTheSwapCheckFirst(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int], db: DbProbe
) -> None:
    held = await madeHold(staffClient, customers["prime"], [stock["S 1"]])
    made = await madeLoad(staffClient, holdId=held["id"])
    asked = await scan(staffClient, made["id"], "S 4")
    assert asked.status_code == 409
    body = asked.json()
    assert body["code"] == "SWAP_CHECK_REQUIRED"
    assert (body["data"]["scanned"]["rollNo"], body["data"]["held"]["rollNo"]) == ("S 4", "S 1")
    assert await db.fetchval("SELECT count(*) FROM dispatch_load_scans") == 0
    noNote = await scan(
        staffClient, made["id"], "S 4", swapForRollId=stock["S 1"], swapReason="other"
    )
    assert noNote.status_code == 400
    wrong = await scan(
        staffClient, made["id"], "S 4", swapForRollId=stock["S 3"], swapReason="damaged"
    )
    assert wrong.status_code == 400
    swap = await scanned(
        staffClient, made["id"], "S 4", swapForRollId=stock["S 1"], swapReason="damaged"
    )
    assert (swap["result"], swap["reason"], swap["onLoad"]) == ("amber", "swap", True)
    assert swap["swapFor"] == {"rollId": stock["S 1"], "rollNo": "S 1"}
    seen = await load(staffClient, made["id"])
    assert (seen["tally"]["swaps"], seen["tally"]["left"], seen["toLoad"]) == (1, 0, [])


async def testAFinalizedSwapWaitsForAnAdmin(
    staffClient: AsyncClient,
    adminClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
    db: DbProbe,
) -> None:
    sent = await swappedDispatch(staffClient, customers, stock)
    assert [item["rollNo"] for item in sent["rolls"]] == ["S 4"]
    assert sent["needsReview"] is True
    swap = sent["swaps"][0]
    assert (swap["held"]["rollNo"], swap["scanned"]["rollNo"], swap["sameSpec"]) == (
        "S 1",
        "S 4",
        True,
    )
    assert swap["held"]["status"] == "on_hold"
    assert (sent["load"]["matched"], sent["load"]["swapped"], sent["load"]["loaded"]) == (0, 1, 1)
    assert sent["actions"]["cancel"] is False
    assert (await dispatch(adminClient, sent["id"]))["actions"]["resolveSwaps"] is True
    kinds = await db.fetch("SELECT kind FROM notification_outbox")
    assert {row["kind"] for row in kinds} == {"dispatch_review"}
    listed = await staffClient.get(DISPATCHES, params={"needsReview": "true"})
    assert [item["id"] for item in listed.json()["data"]["items"]] == [sent["id"]]
    cancel = await adminClient.post(
        f"{DISPATCHES}/{sent['id']}/cancel", json={"reason": "Wrong truck"}
    )
    assert cancel.status_code == 400
    assert (await resolve(staffClient, sent, "confirm")).status_code == 403


async def testConfirmReleasesTheHeldRoll(
    staffClient: AsyncClient,
    adminClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
) -> None:
    sent = await swappedDispatch(staffClient, customers, stock)
    response = await resolve(adminClient, sent, "confirm")
    assert response.status_code == 200, response.text
    decided = response.json()["data"]
    assert (decided["needsReview"], decided["swaps"][0]["resolution"]) == (False, "confirm")
    assert (await roll(staffClient, stock["S 1"]))["status"] == "available"
    assert decided["swaps"][0]["held"]["hold"] is None
    again = await resolve(adminClient, sent, "confirm")
    assert again.status_code == 400
    assert decided["actions"]["cancel"] is True


async def testBothWentAddsTheHeldRollToTheDispatch(
    staffClient: AsyncClient,
    adminClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
) -> None:
    sent = await swappedDispatch(staffClient, customers, stock)
    response = await resolve(adminClient, sent, "both_went")
    assert response.status_code == 200, response.text
    decided = response.json()["data"]
    assert sorted(item["rollNo"] for item in decided["rolls"]) == ["S 1", "S 4"]
    assert (await roll(staffClient, stock["S 1"]))["status"] == "dispatched"


async def testInvestigateMarksTheHeldRollMissingUntilFound(
    staffClient: AsyncClient,
    adminClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
    db: DbProbe,
) -> None:
    sent = await swappedDispatch(staffClient, customers, stock)
    heldId = await db.fetchval("SELECT hold_id FROM hold_items WHERE roll_id = $1", stock["S 1"])
    response = await resolve(adminClient, sent, "investigate")
    assert response.status_code == 200, response.text
    assert (await roll(staffClient, stock["S 1"]))["status"] == "missing"
    reason = await db.fetchval(
        "SELECT release_reason FROM hold_items WHERE roll_id = $1", stock["S 1"]
    )
    assert reason == "missing"
    assert (await hold(staffClient, heldId))["status"] == "closed"
    detail = await roll(adminClient, stock["S 1"])
    assert detail["actions"]["found"] is True
    assert (await roll(staffClient, stock["S 1"]))["actions"]["found"] is False
    body = {"version": detail["version"], "reason": "Behind bay C"}
    found = await adminClient.post(f"/api/v1/rolls/{stock['S 1']}/found", json=body)
    assert found.status_code == 200, found.text
    assert (await roll(staffClient, stock["S 1"]))["status"] == "available"


async def testIdleOpenListsAreAbandonedByTheJob(
    staffClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
    database: Database,
    settings: Settings,
    db: DbProbe,
) -> None:
    idle = await madeLoad(staffClient, customerId=customers["prime"])
    busy = await madeLoad(staffClient, customerId=customers["apex"])
    await db.execute(
        "UPDATE dispatch_loads SET last_activity_at = now() - interval '25 hours',"
        " opened_at = now() - interval '26 hours' WHERE id = $1",
        idle["id"],
    )
    async with database.sessionFactory() as session:
        abandoned = await buildLoadChangeService(session, settings).abandonIdle(datetime.now(UTC))
    assert abandoned == 1
    gone = await load(staffClient, idle["id"])
    assert (gone["status"], gone["abandonedBy"]) == ("abandoned", None)
    assert gone["abandonReason"] == "No scans or changes for 24 hours"
    assert (await load(staffClient, busy["id"]))["status"] == "open"
