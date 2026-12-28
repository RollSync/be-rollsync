# Holds through the API: the New hold rules per role, creating a hold (rolls
# go on hold, safe to retry), what can't be held and why, the Holds list (tabs,
# counts, totals, search, filters, dropdowns), and what Inventory and roll
# details show about a held roll.

from typing import Any

import pytest
from httpx import AsyncClient

from app.constants.const_settings import SETTING_HOLD_DEFAULT_DAYS
from tests.api.test_route_inwards import setSetting
from tests.api.test_route_rolls import ROWS, fieldErrors, listRolls, receive, roll, rollIds
from tests.support.accounts import DbProbe
from tests.support.holds import HOLDS, createHold, hold, inDays, listHolds, madeHold


@pytest.fixture
async def stock(staffClient: AsyncClient, masters: dict[str, int], db: DbProbe) -> dict[str, int]:
    await receive(staffClient, masters["mill"], *ROWS)
    return await rollIds(db)


async def rules(client: AsyncClient) -> dict[str, Any]:
    response = await client.get(f"{HOLDS}/rules")
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


async def testTheRulesFollowTheRoleAndTheSetting(
    staffClient: AsyncClient, adminClient: AsyncClient, viewerClient: AsyncClient, db: DbProbe
) -> None:
    await setSetting(db, SETTING_HOLD_DEFAULT_DAYS, 3)
    staff = await rules(staffClient)
    assert staff["defaultDays"] == 3
    assert staff["latestExpiresAt"] == staff["defaultExpiresAt"]
    assert (staff["noExpiryAllowed"], staff["canCreate"], staff["canChangeExpiry"]) == (
        False,
        True,
        False,
    )
    admin = await rules(adminClient)
    assert (admin["latestExpiresAt"], admin["noExpiryAllowed"], admin["canChangeExpiry"]) == (
        None,
        True,
        True,
    )
    assert (await rules(viewerClient))["canCreate"] is False


async def testAHoldPutsItsRollsOnHoldAndARetryReturnsIt(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int], db: DbProbe
) -> None:
    body = {
        "clientRequestId": "6f1c2a8e-5a52-4d7e-9a43-1f3c8a0b9d11",
        "targetDispatchDate": inDays(1)[:10],
        "notes": "  For the January order  ",
    }
    response = await createHold(
        staffClient, customers["prime"], [stock["S 2"], stock["S 1"]], **body
    )
    assert response.status_code == 200, response.text
    made = response.json()["data"]
    assert made["holdNo"].startswith("H-")
    assert (made["status"], made["rollCount"], made["totalKg"]) == ("active", 2, "1010.50")
    assert made["customer"] == {"id": customers["prime"], "name": "Prime Flexipack", "city": "Pune"}
    assert made["notes"] == "For the January order"
    assert [item["rollNo"] for item in made["rolls"]] == ["S 1", "S 2"]
    assert made["actions"] == {
        "addRolls": True,
        "release": True,
        "edit": True,
        "changeExpiry": False,
    }
    again = await createHold(staffClient, customers["prime"], [stock["S 3"]], **body)
    assert again.json()["data"]["id"] == made["id"]
    assert await db.fetchval("SELECT count(*) FROM holds") == 1
    statuses = await db.fetch("SELECT roll_no, status, version FROM rolls ORDER BY roll_no")
    assert [(row["status"], row["version"]) for row in statuses] == [
        ("on_hold", 2),
        ("on_hold", 2),
        ("available", 1),
    ]
    moves = await db.fetch("SELECT type, hold_id, user_id FROM roll_movements WHERE type = 'hold'")
    assert {(move["hold_id"], move["user_id"] is not None) for move in moves} == {
        (made["id"], True)
    }


async def testTheHoldIsRecordedInTheAuditLog(
    staffClient: AsyncClient,
    adminClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
) -> None:
    made = await madeHold(staffClient, customers["prime"], [stock["S 1"]])
    response = await adminClient.get("/api/v1/audit", params={"entityType": "hold"})
    entry = response.json()["data"]["items"][0]
    assert entry["action"] == "hold.create"
    assert entry["entityLabel"] == made["holdNo"]
    assert entry["summary"] == f"Held 1 roll for Prime Flexipack ({made['holdNo']})"


async def testWhatCantBeHeldIsNamedAndNothingIsSaved(
    staffClient: AsyncClient,
    adminClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
    db: DbProbe,
) -> None:
    first = await madeHold(staffClient, customers["prime"], [stock["S 1"]])
    await db.execute("UPDATE rolls SET status = 'written_off' WHERE id = $1", stock["S 3"])
    response = await createHold(
        staffClient, customers["apex"], [stock["S 2"], stock["S 1"], stock["S 3"], 999999]
    )
    assert response.status_code == 409
    body = response.json()
    assert (body["code"], body["message"]) == (
        "ROLLS_UNAVAILABLE",
        "3 of these rolls can't be held",
    )
    reasons = {item["rollId"]: (item["rollNo"], item["reason"]) for item in body["data"]["rolls"]}
    assert reasons == {
        999999: (None, "Roll not found"),
        stock["S 1"]: ("S 1", f"On hold for Prime Flexipack ({first['holdNo']})"),
        stock["S 3"]: ("S 3", "Written off, not available"),
    }
    assert await db.fetchval("SELECT count(*) FROM holds") == 1
    assert await db.fetchval("SELECT status FROM rolls WHERE id = $1", stock["S 2"]) == "available"


@pytest.mark.parametrize(
    ("change", "field", "reason"),
    [
        ({"expiresAt": inDays(-0.1)}, "expiresAt", "Choose a time in the future"),
        ({"expiresAt": inDays(5)}, "expiresAt", "Only an admin can hold for longer than 2 days"),
        ({"expiresAt": None}, "expiresAt", "Only an admin can hold without an expiry"),
        (
            {"targetDispatchDate": "2020-01-01"},
            "targetDispatchDate",
            "Choose today or a later date",
        ),
        ({"customerId": 999999}, "customerId", "Customer not found"),
    ],
)
async def testStaffChoicesAreChecked(
    staffClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
    change: dict[str, Any],
    field: str,
    reason: str,
) -> None:
    response = await createHold(staffClient, customers["prime"], [stock["S 1"]], **change)
    assert response.status_code == 400
    assert fieldErrors(response) == {field: reason}


async def testAnInactiveCustomerGetsNoNewHold(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int]
) -> None:
    response = await createHold(staffClient, customers["closed"], [stock["S 1"]])
    assert fieldErrors(response) == {
        "customerId": "This customer is inactive, so rolls can't be held for them"
    }


async def testAdminsMayHoldLongerOrWithoutExpiry(
    adminClient: AsyncClient, customers: dict[str, int], stock: dict[str, int]
) -> None:
    long = await createHold(adminClient, customers["prime"], [stock["S 1"]], expiresAt=inDays(30))
    assert long.status_code == 200, long.text
    endless = await createHold(adminClient, customers["apex"], [stock["S 2"]], expiresAt=None)
    assert endless.json()["data"]["expiresAt"] is None


async def testRequestsAreCheckedBeforeTheyReachTheService(
    staffClient: AsyncClient,
    viewerClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
) -> None:
    assert (await createHold(viewerClient, customers["prime"], [stock["S 1"]])).status_code == 403
    repeated = await createHold(staffClient, customers["prime"], [stock["S 1"], stock["S 1"]])
    assert repeated.status_code == 400
    empty = await createHold(staffClient, customers["prime"], [])
    assert empty.status_code == 400
    naive = await createHold(
        staffClient, customers["prime"], [stock["S 1"]], expiresAt="2030-01-01T10:00:00"
    )
    assert naive.status_code == 400
    assert (await viewerClient.get(f"{HOLDS}/999999")).status_code == 404


async def testInventoryAndRollDetailsShowTheHold(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int]
) -> None:
    made = await madeHold(staffClient, customers["prime"], [stock["S 1"]])
    expected = {
        "id": made["id"],
        "holdNo": made["holdNo"],
        "customer": {"id": customers["prime"], "name": "Prime Flexipack"},
        "expiresAt": made["expiresAt"],
    }
    page = await listRolls(staffClient, tab="on_hold")
    assert [(item["rollNo"], item["hold"]) for item in page["items"]] == [("S 1", expected)]
    available = await listRolls(staffClient, tab="available")
    assert {item["hold"] is None for item in available["items"]} == {True}
    mine = await listRolls(staffClient, customerId=customers["prime"])
    assert [item["rollNo"] for item in mine["items"]] == ["S 1"]
    assert (await listRolls(staffClient, customerId=customers["apex"]))["total"] == 0
    options = (await staffClient.get("/api/v1/rolls/filter-options")).json()["data"]
    assert options["customers"] == [{"id": customers["prime"], "name": "Prime Flexipack"}]
    detail = await roll(staffClient, stock["S 1"])
    assert detail["hold"] == expected
    assert detail["actions"]["hold"] is False
    event = detail["history"][0]
    assert (event["kind"], event["toStatus"], event["hold"]) == (
        "hold",
        "on_hold",
        {"id": made["id"], "holdNo": made["holdNo"], "customerName": "Prime Flexipack"},
    )


async def testTheListHasTabsCountsTotalsAndFilters(
    staffClient: AsyncClient,
    adminClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
    db: DbProbe,
) -> None:
    soon = await madeHold(staffClient, customers["prime"], [stock["S 1"], stock["S 2"]])
    await db.execute(
        "UPDATE holds SET expires_at = now() + interval '1 minute' WHERE id = $1", soon["id"]
    )
    later = await createHold(
        adminClient,
        customers["apex"],
        [stock["S 3"]],
        expiresAt=inDays(10),
        targetDispatchDate=inDays(3)[:10],
    )
    later = later.json()["data"]
    page = await listHolds(staffClient)
    assert [item["holdNo"] for item in page["items"]] == [soon["holdNo"], later["holdNo"]]
    assert (page["total"], page["counts"]["active"], page["rollsOnHold"], page["kgOnHold"]) == (
        2,
        2,
        3,
        "1310.50",
    )
    first = page["items"][0]
    assert (first["rollCount"], first["totalKg"], first["expiryChanged"]) == (2, "1010.50", False)
    today = await listHolds(staffClient, tab="ending_today")
    assert [item["id"] for item in today["items"]] == [soon["id"]]
    assert (today["rollsOnHold"], today["kgOnHold"]) == (2, "1010.50")
    assert (await listHolds(staffClient, search=later["holdNo"].lower()))["total"] == 1
    assert (await listHolds(staffClient, search="prime"))["items"][0]["id"] == soon["id"]
    byCustomer = await listHolds(staffClient, customerId=customers["apex"])
    assert [item["id"] for item in byCustomer["items"]] == [later["id"]]
    target = inDays(3)[:10]
    byTarget = await listHolds(staffClient, targetFrom=target, targetTo=target)
    assert [item["id"] for item in byTarget["items"]] == [later["id"]]
    backwards = await staffClient.get(
        HOLDS, params={"targetFrom": target, "targetTo": "2020-01-01"}
    )
    assert fieldErrors(backwards) == {"targetTo": "The end date is before the start date"}
    newest = await listHolds(staffClient, sort="createdAt", order="desc")
    assert newest["items"][0]["id"] == later["id"]
    options = (
        await staffClient.get(f"{HOLDS}/filter-options", params={"customerId": customers["apex"]})
    ).json()["data"]
    assert [customer["name"] for customer in options["customers"]] == [
        "Apex Packaging",
        "Prime Flexipack",
    ]
    assert len(options["creators"]) == 1
    assert (await listHolds(staffClient, tab="closed"))["total"] == 0


async def testAViewerSeesHoldsButMayChangeNothing(
    staffClient: AsyncClient,
    viewerClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
) -> None:
    made = await madeHold(staffClient, customers["prime"], [stock["S 1"]])
    seen = await hold(viewerClient, made["id"])
    assert set(seen["actions"].values()) == {False}
    assert (await listHolds(viewerClient))["total"] == 1
