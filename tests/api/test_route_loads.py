# Loading lists through the API: a list from a hold or for a customer, the
# answer each scan gets (green, amber, red) and its safe retry, one active list
# per hold and per roll, planned rolls, Finish and abandon, Finalize into a
# dispatch (unscanned held rolls stay on hold), and who may do what.

from datetime import date, timedelta
from typing import Any

import pytest
from httpx import AsyncClient

from tests.api.test_route_rolls import ROWS, fieldErrors, receive, roll, rollIds
from tests.support.accounts import DbProbe
from tests.support.dispatch import createDispatch, dispatch
from tests.support.holds import createHold, hold, madeHold
from tests.support.loads import (
    LOADS,
    abandon,
    createLoad,
    finalize,
    finish,
    load,
    madeLoad,
    scan,
    scanned,
)
from tests.support.offers import createOffer

SAME_SPEC = "S 4,BOPP,Corona,20,1000,505,A-02"


@pytest.fixture
async def stock(staffClient: AsyncClient, masters: dict[str, int], db: DbProbe) -> dict[str, int]:
    await receive(staffClient, masters["mill"], *ROWS, SAME_SPEC)
    return await rollIds(db)


def answer(found: dict[str, Any]) -> tuple[str, str, bool]:
    return found["result"], found["reason"], found["onLoad"]


async def testAListFromAHoldLoadsItsRollsAndFinalizesIntoADispatch(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int]
) -> None:
    held = await madeHold(staffClient, customers["prime"], [stock["S 1"], stock["S 3"]])
    made = await madeLoad(staffClient, holdId=held["id"])
    assert made["loadNo"].startswith("L-")
    assert (made["status"], made["customer"]["name"], made["hold"]["holdNo"]) == (
        "open",
        "Prime Flexipack",
        held["holdNo"],
    )
    assert [item["rollNo"] for item in made["toLoad"]] == ["S 1", "S 3"]
    assert answer(await scanned(staffClient, made["id"], "s1")) == ("green", "in_hold", True)
    assert answer(await scanned(staffClient, made["id"], "S 1")) == ("amber", "repeat", False)
    other = await scanned(staffClient, made["id"], "S 2")
    assert answer(other) == ("red", "other_spec", False)
    assert other["spec"] == "BOPP · 20 mic · 1,200 mm"
    assert answer(await scanned(staffClient, made["id"], "NOPE")) == ("red", "unknown", False)
    seen = await load(staffClient, made["id"])
    assert (seen["tally"]["loaded"], seen["tally"]["left"]) == (1, 1)
    assert [item["rollNo"] for item in seen["toLoad"]] == ["S 3"]
    assert (await roll(staffClient, stock["S 1"]))["status"] == "on_hold"
    response = await finalize(staffClient, made["id"])
    assert response.status_code == 200, response.text
    done = response.json()["data"]
    assert done["status"] == "finalized"
    assert (done["tally"]["expected"], done["tally"]["loaded"], done["tally"]["left"]) == (2, 1, 1)
    sent = await dispatch(staffClient, done["dispatch"]["id"])
    assert [item["rollNo"] for item in sent["rolls"]] == ["S 1"]
    assert (sent["needsReview"], sent["load"]["loadNo"], sent["swaps"]) == (
        False,
        made["loadNo"],
        [],
    )
    assert (await roll(staffClient, stock["S 1"]))["status"] == "dispatched"
    assert (await roll(staffClient, stock["S 3"]))["status"] == "on_hold"
    assert (await hold(staffClient, held["id"]))["status"] == "active"
    again = await scan(staffClient, made["id"], "S 3")
    assert again.status_code == 400


async def testARetriedScanGetsTheFirstAnswerBack(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int], db: DbProbe
) -> None:
    made = await madeLoad(staffClient, customerId=customers["prime"])
    scanId = "8b0f4a8e-1f7e-4a39-9f8e-0d5c2f6c1a11"
    first = await scanned(staffClient, made["id"], "S 2", clientScanId=scanId)
    retry = await scanned(staffClient, made["id"], "S 2", clientScanId=scanId)
    assert retry == first
    assert first["message"] == "Not on this hold or list"
    assert await db.fetchval("SELECT count(*) FROM dispatch_load_scans") == 1
    elsewhere = await madeLoad(staffClient, customerId=customers["apex"])
    clash = await scan(staffClient, elsewhere["id"], "S 2", clientScanId=scanId)
    assert clash.status_code == 409


async def testAHoldIsLoadedOnOneActiveListAtATime(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int]
) -> None:
    held = await madeHold(staffClient, customers["prime"], [stock["S 1"]])
    first = await madeLoad(staffClient, holdId=held["id"])
    busy = await createLoad(staffClient, holdId=held["id"])
    assert busy.status_code == 400
    assert first["loadNo"] in busy.text
    both = await createLoad(staffClient, holdId=held["id"], customerId=customers["prime"])
    assert both.status_code == 400
    gone = await createLoad(staffClient, customerId=customers["closed"])
    assert gone.status_code == 400
    assert (await abandon(staffClient, first["id"])).status_code == 200
    assert (await createLoad(staffClient, holdId=held["id"])).status_code == 200


async def testARollOnATruckCantGoAnywhereElse(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int]
) -> None:
    first = await madeLoad(staffClient, customerId=customers["prime"])
    added = await staffClient.post(f"{LOADS}/{first['id']}/rolls", json={"rollIds": [stock["S 2"]]})
    assert added.status_code == 200, added.text
    assert added.json()["data"]["toLoad"][0]["planned"] is True
    assert answer(await scanned(staffClient, first["id"], "S 2")) == ("green", "on_list", True)
    second = await madeLoad(staffClient, customerId=customers["apex"])
    refused = await staffClient.post(
        f"{LOADS}/{second['id']}/rolls", json={"rollIds": [stock["S 2"]]}
    )
    assert refused.status_code == 409
    assert refused.json()["data"]["rolls"][0]["reason"] == f"On loading list {first['loadNo']}"
    red = await scanned(staffClient, second["id"], "S 2")
    assert answer(red) == ("red", "other_load", False)
    assert red["message"] == f"On loading list {first['loadNo']}"
    desk = await createDispatch(staffClient, customers["apex"], [stock["S 2"]])
    assert desk.status_code == 409
    onTruck = f"On loading list {first['loadNo']}"
    held = await createHold(staffClient, customers["apex"], [stock["S 2"]])
    assert held.status_code == 409
    assert held.json()["data"]["rolls"][0]["reason"] == onTruck
    offered = await createOffer(staffClient, customers["apex"], [(stock["S 2"], "180")])
    assert offered.status_code == 409
    assert offered.json()["data"]["rolls"][0]["reason"] == onTruck
    candidates = await staffClient.get(
        "/api/v1/offers/candidates", params={"customerId": customers["apex"]}
    )
    assert "S 2" not in [item["rollNo"] for item in candidates.json()["data"]["items"]]
    remove = await staffClient.delete(f"{LOADS}/{first['id']}/rolls/{stock['S 2']}")
    assert remove.status_code == 400
    scanId = (await load(staffClient, first["id"]))["scans"][0]["id"]
    off = await staffClient.post(
        f"{LOADS}/{first['id']}/scans/{scanId}/remove", json={"reason": "Wrong truck"}
    )
    assert off.status_code == 200, off.text
    assert (await createDispatch(staffClient, customers["apex"], [stock["S 2"]])).status_code == 200


async def testFinishStopsScanningAndAbandonLeavesHoldsAsTheyWere(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int]
) -> None:
    held = await madeHold(staffClient, customers["prime"], [stock["S 1"]])
    made = await madeLoad(staffClient, holdId=held["id"])
    nothing = await finalize(staffClient, made["id"])
    assert nothing.status_code == 400
    await scanned(staffClient, made["id"], "S 1")
    finished = await finish(staffClient, made["id"])
    assert finished.status_code == 200, finished.text
    loaded = finished.json()["data"]
    assert (loaded["status"], loaded["actions"]["scan"], loaded["actions"]["finalize"]) == (
        "loaded",
        False,
        True,
    )
    assert (await scan(staffClient, made["id"], "S 4")).status_code == 400
    stale = await staffClient.post(f"{LOADS}/{made['id']}/finish", json={"version": 1})
    assert stale.status_code in (400, 409)
    gone = await abandon(staffClient, made["id"])
    assert gone.status_code == 200, gone.text
    assert gone.json()["data"]["abandonReason"] == "Truck cancelled"
    assert gone.json()["data"]["tally"]["expected"] == 1
    assert (await roll(staffClient, stock["S 1"]))["status"] == "on_hold"
    assert (
        await createDispatch(staffClient, customers["prime"], [stock["S 1"]])
    ).status_code == 200


async def testTheInvoiceDetailsCanBeFilledInWhileLoading(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int]
) -> None:
    made = await madeLoad(staffClient, customerId=customers["prime"])
    body = {"version": made["version"], "invoiceNo": "INV/77", "transporter": "Shree"}
    changed = await staffClient.patch(f"{LOADS}/{made['id']}", json=body)
    assert changed.status_code == 200, changed.text
    edited = changed.json()["data"]
    assert (edited["invoiceNo"], edited["transporter"], edited["version"]) == ("INV/77", "Shree", 2)
    empty = await staffClient.patch(f"{LOADS}/{made['id']}", json={"version": 2})
    assert empty.status_code == 400
    later = {"version": 2, "dispatchDate": (date.today() + timedelta(days=5)).isoformat()}
    tooLate = await staffClient.patch(f"{LOADS}/{made['id']}", json=later)
    assert tooLate.status_code == 400
    assert fieldErrors(tooLate) == {"dispatchDate": "The invoice date can be at most 1 day ahead"}


async def testTheListOfListsCountsEachTab(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int]
) -> None:
    first = await madeLoad(staffClient, customerId=customers["prime"])
    await madeLoad(staffClient, customerId=customers["apex"])
    await abandon(staffClient, first["id"])
    response = await staffClient.get(LOADS, params={"tab": "active"})
    assert response.status_code == 200, response.text
    page = response.json()["data"]
    assert page["counts"] == {"active": 1, "finalized": 0, "abandoned": 1}
    assert [item["customer"]["name"] for item in page["items"]] == ["Apex Packaging"]
    found = await staffClient.get(LOADS, params={"tab": "abandoned", "search": first["loadNo"]})
    assert found.json()["data"]["total"] == 1


async def testReadyHoldsAreActiveHoldsNoListIsLoading(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int]
) -> None:
    first = await madeHold(staffClient, customers["prime"], [stock["S 1"]])
    second = await madeHold(staffClient, customers["apex"], [stock["S 3"]])
    await madeLoad(staffClient, holdId=first["id"])
    response = await staffClient.get(f"{LOADS}/ready-holds")
    assert response.status_code == 200, response.text
    assert [item["id"] for item in response.json()["data"]["holds"]] == [second["id"]]


async def testViewersSeeListsButCantLoad(
    staffClient: AsyncClient,
    viewerClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
) -> None:
    made = await madeLoad(staffClient, customerId=customers["prime"])
    seen = await load(viewerClient, made["id"])
    assert seen["actions"] == {
        "scan": False,
        "plan": False,
        "edit": False,
        "finish": False,
        "finalize": False,
        "abandon": False,
    }
    assert (await createLoad(viewerClient, customerId=customers["prime"])).status_code == 403
    assert (await scan(viewerClient, made["id"], "S 1")).status_code == 403
    assert (await viewerClient.get(f"{LOADS}/ready-holds")).status_code == 403
