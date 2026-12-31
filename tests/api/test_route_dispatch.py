# Dispatch through the API: the check before dispatching (rows, held rolls
# left out), dispatching (rolls go out, holds hand over and close), the
# refusals (held for another customer, invoice number reused, scan-only),
# an admin's override, retries, cancelling and returns, and the list, the
# sheets and who may do what.

from datetime import date, datetime, timedelta

import pytest
from httpx import AsyncClient

from tests.api.test_route_inwards import setSetting
from tests.api.test_route_rolls import ROWS, fieldErrors, receive, roll, rollIds
from tests.support.accounts import DbProbe, UserSeed
from tests.support.dispatch import DISPATCHES, check, createDispatch, dispatch, madeDispatch
from tests.support.holds import hold, madeHold
from tests.support.sheets import sheetFacts

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
# S 4 has S 1's spec, so holding it and dispatching S 1 leaves it out.
SAME_SPEC = "S 4,BOPP,Corona,20,1000,505,A-02"


@pytest.fixture
async def stock(staffClient: AsyncClient, masters: dict[str, int], db: DbProbe) -> dict[str, int]:
    await receive(staffClient, masters["mill"], *ROWS, SAME_SPEC)
    return await rollIds(db)


async def testTheCheckListsTheRollsAndTheCustomersHeldRollsLeftOut(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int]
) -> None:
    await madeHold(staffClient, customers["prime"], [stock["S 4"]])
    response = await check(staffClient, customers["prime"], [stock["S 1"], stock["S 3"]])
    assert response.status_code == 200, response.text
    checked = response.json()["data"]
    assert [row["rollNo"] for row in checked["rows"]] == ["S 1", "S 3"]
    assert [row["rollNo"] for row in checked["leftOnHold"]] == ["S 4"]
    assert checked["canOverride"] is False
    assert checked["rows"][0]["problem"] is None
    first = checked["rows"][0]
    assert first["dispatchWeightKg"] == first["expectedKg"]
    missing = await check(staffClient, customers["prime"], [999999])
    assert missing.status_code == 400


async def testDispatchingSendsTheRollsOutAndClosesTheirHold(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int], db: DbProbe
) -> None:
    held = await madeHold(staffClient, customers["prime"], [stock["S 1"]])
    made = await madeDispatch(staffClient, customers["prime"], [stock["S 1"], stock["S 2"]])
    assert made["dispatchNo"].startswith("D-")
    assert (made["status"], made["rollCount"], made["weightKg"]) == ("completed", 2, "200.00")
    assert [item["fromHold"] for item in made["rolls"]] == [
        {"id": held["id"], "holdNo": held["holdNo"]},
        None,
    ]
    statuses = await db.fetch("SELECT status FROM rolls WHERE roll_no IN ('S 1', 'S 2')")
    assert {row["status"] for row in statuses} == {"dispatched"}
    closed = await hold(staffClient, held["id"])
    assert (closed["status"], closed["closeReason"]) == ("closed", "dispatched")
    [left] = closed["released"]
    assert (left["rollNo"], left["kind"]) == ("S 1", "dispatch")
    assert left["dispatch"] == {
        "id": made["id"],
        "dispatchNo": made["dispatchNo"],
        "customerName": "Prime Flexipack",
        "weightKg": "100.00",
    }
    detail = await roll(staffClient, stock["S 1"])
    assert detail["dispatch"]["dispatchNo"] == made["dispatchNo"]
    assert detail["dispatch"]["customer"]["name"] == "Prime Flexipack"
    event = detail["history"][0]
    assert (event["kind"], event["dispatch"]["dispatchNo"]) == ("dispatch", made["dispatchNo"])
    assert made["actions"] == {"cancel": False, "returnRolls": False, "resolveSwaps": False}


async def testARetryReturnsTheSameDispatch(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int], db: DbProbe
) -> None:
    first = await createDispatch(
        staffClient,
        customers["prime"],
        [stock["S 1"]],
        clientRequestId="7d3c7a52-2f4f-4a41-9bb0-5d7d2f0b1a11",
        invoiceNo="INV/1",
    )
    again = await createDispatch(
        staffClient,
        customers["prime"],
        [stock["S 1"]],
        clientRequestId="7d3c7a52-2f4f-4a41-9bb0-5d7d2f0b1a11",
        invoiceNo="INV/1",
    )
    assert first.json()["data"]["id"] == again.json()["data"]["id"]
    assert await db.fetchval("SELECT count(*) FROM dispatches") == 1


async def testAnInvoiceNumberIsUsedOncePerFinancialYear(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int]
) -> None:
    first = await createDispatch(staffClient, customers["apex"], [stock["S 2"]], invoiceNo="A/77")
    assert first.status_code == 200, first.text
    reused = await createDispatch(
        staffClient, customers["apex"], [stock["S 3"]], invoiceNo=" a/77 "
    )
    assert reused.status_code == 400
    assert "already on D-" in fieldErrors(reused)["invoiceNo"]


async def testTheDateMayBeAtMostADayAheadAndARollListedOnce(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int]
) -> None:
    ahead = (date.today() + timedelta(days=3)).isoformat()
    late = await createDispatch(staffClient, customers["prime"], [stock["S 1"]], invoiceDate=ahead)
    assert "invoiceDate" in fieldErrors(late)
    twice = await createDispatch(staffClient, customers["prime"], [stock["S 1"], stock["S 1"]])
    assert "items" in fieldErrors(twice)
    inactive = await createDispatch(staffClient, customers["closed"], [stock["S 1"]])
    assert "customerId" in fieldErrors(inactive)


async def testARollHeldForAnotherCustomerNeedsAnAdminsReason(
    staffClient: AsyncClient,
    adminClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
    db: DbProbe,
) -> None:
    held = await madeHold(staffClient, customers["apex"], [stock["S 1"]])
    refused = await createDispatch(staffClient, customers["prime"], [stock["S 1"]])
    assert refused.status_code == 409
    assert refused.json()["data"]["rolls"][0]["rollNo"] == "S 1"
    noReason = await createDispatch(adminClient, customers["prime"], [stock["S 1"]])
    assert "overrideReason" in fieldErrors(noReason)
    await db.addUser(UserSeed(email="other.admin@example.com", role="admin"))
    allowed = await createDispatch(
        adminClient, customers["prime"], [stock["S 1"]], overrideReason="Apex agreed by phone"
    )
    assert allowed.status_code == 200, allowed.text
    closed = await hold(staffClient, held["id"])
    assert (closed["status"], closed["closeReason"]) == ("closed", "dispatched")
    assert closed["released"][0]["dispatch"]["customerName"] == "Prime Flexipack"
    reason = await db.fetchval(
        "SELECT reason FROM roll_movements WHERE roll_id = $1 AND type = 'dispatch'", stock["S 1"]
    )
    assert "Apex agreed by phone" in reason
    told = await db.fetch("SELECT to_address FROM notification_outbox WHERE kind = 'override_used'")
    assert [row["to_address"] for row in told] == ["other.admin@example.com"]


async def testANotAvailableRollIsRefused(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int]
) -> None:
    await madeDispatch(staffClient, customers["prime"], [stock["S 1"]])
    again = await createDispatch(staffClient, customers["apex"], [stock["S 1"]])
    assert again.status_code == 409
    assert again.json()["data"]["rolls"][0]["rollId"] == stock["S 1"]


async def testScanOnlyDispatchIsRefusedByHand(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int], db: DbProbe
) -> None:
    await setSetting(db, "dispatch_requires_scan", True)
    response = await createDispatch(staffClient, customers["prime"], [stock["S 1"]])
    assert response.status_code == 400
    assert await db.fetchval("SELECT count(*) FROM dispatches") == 0


async def testAnAdminCanReturnSomeRollsThenCancelTheRest(
    staffClient: AsyncClient,
    adminClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
    db: DbProbe,
) -> None:
    made = await madeDispatch(
        staffClient, customers["prime"], [stock["S 1"], stock["S 2"], stock["S 3"]]
    )
    seen = await dispatch(adminClient, made["id"])
    assert seen["actions"] == {"cancel": True, "returnRolls": True, "resolveSwaps": False}
    forbidden = await staffClient.post(
        f"{DISPATCHES}/{made['id']}/returns", json={"rollIds": [stock["S 3"]], "reason": "Torn"}
    )
    assert forbidden.status_code == 403
    returned = await adminClient.post(
        f"{DISPATCHES}/{made['id']}/returns", json={"rollIds": [stock["S 3"]], "reason": "Torn"}
    )
    assert returned.status_code == 200, returned.text
    after = returned.json()["data"]
    assert (after["rollCount"], after["returnedCount"]) == (2, 1)
    back = next(item for item in after["rolls"] if item["rollNo"] == "S 3")
    assert (back["returned"], back["returnReason"]) == (True, "Torn")
    detail = await roll(staffClient, stock["S 3"])
    assert (detail["status"], detail["dispatch"], detail["history"][0]["kind"]) == (
        "available",
        None,
        "return",
    )
    everything = await adminClient.post(
        f"{DISPATCHES}/{made['id']}/returns",
        json={"rollIds": [stock["S 1"], stock["S 2"]], "reason": "All"},
    )
    assert "rollIds" in fieldErrors(everything)
    cancelled = await adminClient.post(
        f"{DISPATCHES}/{made['id']}/cancel", json={"reason": "Truck broke down"}
    )
    assert cancelled.status_code == 200, cancelled.text
    gone = cancelled.json()["data"]
    assert (gone["status"], gone["cancelReason"]) == ("cancelled", "Truck broke down")
    assert (gone["rollCount"], gone["returnedCount"]) == (2, 1)
    assert {item["rollNo"]: item["returned"] for item in gone["rolls"]} == {
        "S 1": False,
        "S 2": False,
        "S 3": True,
    }
    entries = (await adminClient.get("/api/v1/audit?entityType=dispatch")).json()["data"]
    changes = {entry["action"]: entry["changes"] for entry in entries["items"]}
    assert changes["dispatch.return"] == {
        "rollsOut": {"old": 3, "new": 2},
        "kgOut": {"old": "300.00", "new": "200.00"},
    }
    assert changes["dispatch.cancel"]["status"] == {"old": "completed", "new": "cancelled"}
    assert changes["dispatch.cancel"]["rollsOut"] == {"old": 2, "new": 0}
    assert gone["actions"] == {"cancel": False, "returnRolls": False, "resolveSwaps": False}
    statuses = await db.fetch("SELECT status FROM rolls")
    assert {row["status"] for row in statuses} == {"available"}
    twice = await adminClient.post(f"{DISPATCHES}/{made['id']}/cancel", json={"reason": "Again"})
    assert twice.status_code == 400
    reused = await createDispatch(
        staffClient, customers["apex"], [stock["S 1"]], invoiceNo=made["invoiceNo"]
    )
    assert reused.status_code == 200, reused.text


async def testTheListFiltersAndSumsCompletedDispatches(
    staffClient: AsyncClient,
    adminClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
) -> None:
    kept = await madeDispatch(staffClient, customers["prime"], [stock["S 1"], stock["S 2"]])
    dropped = await madeDispatch(staffClient, customers["apex"], [stock["S 3"]])
    await adminClient.post(f"{DISPATCHES}/{dropped['id']}/cancel", json={"reason": "Wrong"})
    page = (await staffClient.get(DISPATCHES)).json()["data"]
    assert page["total"] == 2
    assert page["summary"] == {"dispatches": 1, "rolls": 2, "weightKg": "200.00"}
    mine = (await staffClient.get(DISPATCHES, params={"customerId": customers["prime"]})).json()
    assert [item["id"] for item in mine["data"]["items"]] == [kept["id"]]
    found = await staffClient.get(DISPATCHES, params={"search": kept["invoiceNo"]})
    assert [item["id"] for item in found.json()["data"]["items"]] == [kept["id"]]
    options = (await staffClient.get(f"{DISPATCHES}/filter-options")).json()["data"]
    assert {item["name"] for item in options["customers"]} == {"Prime Flexipack", "Apex Packaging"}
    names = (await staffClient.get(f"{DISPATCHES}/transporters", params={"search": "shr"})).json()
    assert names["data"]["names"] == ["Shree Logistics"]


async def testTheSheetsDownloadAsExcel(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int]
) -> None:
    draft = await staffClient.post(
        f"{DISPATCHES}/draft-sheet",
        json={
            "customerId": customers["prime"],
            "items": [{"rollId": stock["S 1"], "weightKg": "500.00"}],
        },
    )
    assert (draft.status_code, draft.headers["content-type"]) == (200, XLSX_MEDIA_TYPE)
    facts = sheetFacts(draft.content)
    assert facts["Customer"] == "Prime Flexipack"
    assert isinstance(facts["Printed on"], datetime)
    made = await madeDispatch(staffClient, customers["prime"], [stock["S 1"]])
    for path in (f"{DISPATCHES}/{made['id']}/sheet.xlsx", f"{DISPATCHES}/export.xlsx"):
        response = await staffClient.get(path)
        assert (response.status_code, response.headers["content-type"]) == (200, XLSX_MEDIA_TYPE)
        assert response.content.startswith(b"PK")


async def testReversedDatesAreRefusedForTheListAndTheExport(staffClient: AsyncClient) -> None:
    dates = {"dateFrom": "2026-12-20", "dateTo": "2026-12-19"}
    for path in (DISPATCHES, f"{DISPATCHES}/export.xlsx"):
        refused = await staffClient.get(path, params=dates)
        assert refused.status_code == 400
        assert fieldErrors(refused) == {"dateTo": "Must be on or after the start date"}


async def testTheAuditLogNamesTheDispatch(
    staffClient: AsyncClient,
    adminClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
) -> None:
    made = await madeDispatch(staffClient, customers["prime"], [stock["S 1"]])
    entries = (await adminClient.get("/api/v1/audit?entityType=dispatch")).json()["data"]["items"]
    assert [entry["entityLabel"] for entry in entries] == [made["dispatchNo"]]


async def testViewersSeeDispatchesButCannotDispatch(
    viewerClient: AsyncClient,
    staffClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
) -> None:
    made = await madeDispatch(staffClient, customers["prime"], [stock["S 1"]])
    assert (await viewerClient.get(f"{DISPATCHES}/{made['id']}")).status_code == 200
    refused = await createDispatch(viewerClient, customers["prime"], [stock["S 2"]])
    assert refused.status_code == 403


async def testABadInvoiceNumberSaysWhatIsAllowed(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int]
) -> None:
    response = await createDispatch(
        staffClient, customers["prime"], [stock["S 1"]], invoiceNo="bad no!"
    )
    assert fieldErrors(response) == {
        "body.invoiceNo": "Up to 16 characters: letters, numbers, / or -"
    }


async def testInvoiceAndVehicleNumbersAreKeptInCapitals(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int]
) -> None:
    response = await createDispatch(
        staffClient,
        customers["prime"],
        [stock["S 1"]],
        invoiceNo=" inv/a1 ",
        vehicleNo="gj01ab1234",
    )
    assert response.status_code == 200, response.text
    made = response.json()["data"]
    assert (made["invoiceNo"], made["vehicleNo"]) == ("INV/A1", "GJ01AB1234")
