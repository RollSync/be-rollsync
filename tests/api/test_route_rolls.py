# Rolls through the API: the Inventory list (tabs, counts, kg, filters, sort,
# paging), filter dropdowns, look-up by number, roll details with history,
# actions and scale check, edits by the receiving rules, write-off and
# restore, and the master export.

import io
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient, Response
from openpyxl import load_workbook

from app.constants.const_settings import SETTING_RECEIPT_WEIGHT_WARN_PCT
from tests.api.test_route_inwards import API, confirm, csvOf, draftOf, setSetting
from tests.support.accounts import DbProbe

HEADER = "Roll No,Film,Treatment,Mic,Width,Net Wt,Location"
ROWS = (
    "S 1,BOPP,Corona,20,1000,500,A-01",
    "S 2,BOPP,,20,1200,510.5,",
    "S 3,PET,,12,800,300,B-02",
)


async def receive(client: AsyncClient, supplier: int, *rows: str, **details: str) -> dict[str, Any]:
    draft = await draftOf(client, supplier, csvOf(*rows, header=HEADER), **details)
    response = await confirm(client, draft["id"])
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


async def rollIds(db: DbProbe) -> dict[str, int]:
    return {row["roll_no"]: row["id"] for row in await db.fetch("SELECT id, roll_no FROM rolls")}


@pytest.fixture
async def stock(staffClient: AsyncClient, masters: dict[str, int], db: DbProbe) -> dict[str, int]:
    await receive(staffClient, masters["mill"], *ROWS)
    return await rollIds(db)


async def lookup(client: AsyncClient, number: str) -> Response:
    return await client.get(f"{API}/rolls/by-number", params={"number": number})


async def listRolls(client: AsyncClient, **params: Any) -> dict[str, Any]:
    response = await client.get(f"{API}/rolls", params=params)
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


def numbers(page: dict[str, Any]) -> list[str]:
    return [item["rollNo"] for item in page["items"]]


async def roll(client: AsyncClient, rollId: int) -> dict[str, Any]:
    response = await client.get(f"{API}/rolls/{rollId}")
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


async def edit(client: AsyncClient, rollId: int, **body: Any) -> Response:
    if "version" not in body:
        body["version"] = (await roll(client, rollId))["version"]
    return await client.patch(f"{API}/rolls/{rollId}", json=body)


async def writeOff(client: AsyncClient, rollId: int, **body: Any) -> Response:
    body.setdefault("version", (await roll(client, rollId))["version"])
    return await client.post(f"{API}/rolls/{rollId}/write-off", json=body)


def fieldErrors(response: Response) -> dict[str, str]:
    return {error["field"]: error["reason"] for error in response.json()["data"]["errors"]}


async def testTheListShowsStockWithACountPerTab(
    staffClient: AsyncClient, adminClient: AsyncClient, stock: dict[str, int]
) -> None:
    assert (await writeOff(adminClient, stock["S 3"], reason="Damaged")).status_code == 200
    page = await listRolls(staffClient)
    assert sorted(numbers(page)) == ["S 1", "S 2"]
    assert page["counts"] == {
        "inStock": 2,
        "available": 2,
        "onHold": 0,
        "dispatched": 0,
        "writtenOff": 1,
        "missing": 0,
    }
    assert (page["total"], page["pages"]) == (2, 1)
    item = next(item for item in page["items"] if item["rollNo"] == "S 1")
    assert item["supplier"]["name"] == "Mill A"
    assert (item["film"], item["treatment"], item["micron"], item["locationCode"]) == (
        "BOPP",
        "Corona",
        "20.0",
        "A-01",
    )
    assert item["inwardNo"].startswith("IN-")
    writtenOff = await listRolls(staffClient, tab="written_off")
    assert numbers(writtenOff) == ["S 3"]
    assert writtenOff["counts"]["writtenOff"] == 1


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"film": "BOPP"}, ["S 1", "S 2"]),
        ({"film": ["BOPP", "PET"], "micron": "12"}, ["S 3"]),
        ({"width": ["1000", "800"]}, ["S 1", "S 3"]),
        ({"treatment": ""}, ["S 2", "S 3"]),
        ({"treatment": ["", "Corona"]}, ["S 1", "S 2", "S 3"]),
        ({"location": ""}, ["S 2"]),
        ({"location": ["A-01", "B-02"]}, ["S 1", "S 3"]),
        ({"search": " s2 "}, ["S 2"]),
        ({"search": "s"}, ["S 1", "S 2", "S 3"]),
        ({"search": "%"}, []),
        ({"search": "   "}, ["S 1", "S 2", "S 3"]),
    ],
)
async def testFiltersNarrowTheList(
    staffClient: AsyncClient, stock: dict[str, int], params: dict[str, Any], expected: list[str]
) -> None:
    page = await listRolls(staffClient, sort="rollNo", order="asc", **params)
    assert numbers(page) == expected
    assert page["total"] == len(expected)
    assert page["counts"]["inStock"] == len(expected)


async def testSupplierAndDateFiltersUseTheDelivery(
    staffClient: AsyncClient, masters: dict[str, int], stock: dict[str, int]
) -> None:
    await receive(
        staffClient,
        masters["other"],
        "X 9,PET,,12,800,100,",
        receivedOn="2026-01-05",
        supplierInvoiceDate="2026-01-04",
    )
    other = await listRolls(staffClient, supplierId=masters["other"])
    assert numbers(other) == ["X 9"]
    january = await listRolls(staffClient, receivedFrom="2026-01-01", receivedTo="2026-01-31")
    assert numbers(january) == ["X 9"]
    both = await listRolls(staffClient, supplierId=[masters["mill"], masters["other"]])
    assert both["total"] == 4


async def testSortingAndPaging(staffClient: AsyncClient, stock: dict[str, int]) -> None:
    heaviest = await listRolls(staffClient, sort="millWeightKg", order="desc")
    assert numbers(heaviest) == ["S 2", "S 1", "S 3"]
    second = await listRolls(staffClient, sort="rollNo", order="asc", limit=2, page=2)
    assert (numbers(second), second["total"], second["pages"]) == (["S 3"], 3, 2)
    past = await listRolls(staffClient, limit=2, page=5)
    assert (past["items"], past["total"]) == ([], 3)


async def testBadListParametersAreRefused(staffClient: AsyncClient, stock: dict[str, int]) -> None:
    reversed = await staffClient.get(
        f"{API}/rolls", params={"receivedFrom": "2026-02-01", "receivedTo": "2026-01-01"}
    )
    assert reversed.status_code == 400
    assert fieldErrors(reversed) == {"receivedTo": "Must be on or after the start date"}
    for params in ({"tab": "sold"}, {"sort": "price"}, {"micron": "thin"}, {"search": "x" * 61}):
        assert (await staffClient.get(f"{API}/rolls", params=params)).status_code == 400
    tooMany = [str(value) for value in range(51)]
    assert (await staffClient.get(f"{API}/rolls", params={"film": tooMany})).status_code == 400


async def testFilterOptionsLeaveTheirOwnFilterOut(
    staffClient: AsyncClient, masters: dict[str, int], stock: dict[str, int]
) -> None:
    response = await staffClient.get(f"{API}/rolls/filter-options", params={"film": "PET"})
    options = response.json()["data"]
    assert options["films"] == ["BOPP", "PET"]
    assert (options["microns"], options["widths"]) == (["12.0"], ["800.0"])
    assert options["treatments"] == [None]
    assert options["locations"] == ["B-02"]
    assert options["suppliers"] == [{"id": masters["mill"], "name": "Mill A"}]
    gone = {"film": "PET", "micron": "99", "location": "Z-9", "supplierId": str(masters["other"])}
    kept = (await staffClient.get(f"{API}/rolls/filter-options", params=gone)).json()["data"]
    assert "99" in kept["microns"]
    assert kept["locations"] == ["Z-9"]
    assert {"id": masters["other"], "name": "Mill B"} in kept["suppliers"]
    dispatched = await staffClient.get(f"{API}/rolls/filter-options", params={"tab": "dispatched"})
    assert dispatched.json()["data"]["films"] == []
    unfiltered = (await staffClient.get(f"{API}/rolls/filter-options")).json()["data"]
    assert unfiltered["treatments"] == ["Corona", None]
    assert unfiltered["locations"] == ["A-01", "B-02", None]


async def testLookupFindsARollByItsOwnOrMillNumber(
    staffClient: AsyncClient, masters: dict[str, int], db: DbProbe, stock: dict[str, int]
) -> None:
    found = (await lookup(staffClient, "s1")).json()["data"]["items"]
    assert [item["rollNo"] for item in found] == ["S 1"]
    await setSetting(db, "roll_number_mode", "own")
    await receive(staffClient, masters["other"], "AF/2612 7,PET,,12,800,100,")
    byMill = await lookup(staffClient, "af/2612 7")
    [item] = byMill.json()["data"]["items"]
    assert (item["rollNo"].startswith("RS"), item["millRollNo"]) == (True, "AF/2612 7")
    missing = await lookup(staffClient, "NOPE")
    assert (missing.status_code, missing.json()["message"]) == (404, "No roll has this number")
    for odd in ("..", ".", "/", "%"):
        assert (await lookup(staffClient, odd)).status_code == 404
    assert (await lookup(staffClient, "")).status_code == 400
    assert (await lookup(staffClient, "x" * 61)).status_code == 400


async def testDetailsShowTheDeliveryHistoryAndWhatTheCallerMayDo(
    staffClient: AsyncClient,
    adminClient: AsyncClient,
    viewerClient: AsyncClient,
    stock: dict[str, int],
) -> None:
    detail = await roll(staffClient, stock["S 1"])
    assert (detail["rollNo"], detail["status"], detail["version"]) == ("S 1", "available", 1)
    assert detail["inward"]["supplier"]["name"] == "Mill A"
    assert detail["inward"]["fileName"] == "slip.csv"
    [received] = detail["history"]
    assert (received["kind"], received["toStatus"]) == ("inward", "available")
    assert received["by"]["fullName"]
    edit = detail["actions"]["edit"]
    keys = [field["key"] for field in edit["fields"]]
    assert keys[:3] == ["rollNo", "film", "treatment"]
    assert "millRollNo" not in keys
    assert edit["reasonRequired"] is False
    rollNo = edit["fields"][0]
    assert (rollNo["label"], rollNo["kind"], rollNo["required"]) == ("Roll no.", "text", True)
    assert (detail["actions"]["writeOff"], detail["actions"]["restore"]) == (False, False)
    assert (await roll(adminClient, stock["S 1"]))["actions"]["writeOff"] is True
    viewer = await roll(viewerClient, stock["S 1"])
    assert viewer["actions"] == {
        "edit": None,
        "writeOff": False,
        "restore": False,
        "found": False,
        "hold": False,
        "printLabel": False,
    }
    staff = await roll(staffClient, stock["S 1"])
    assert (staff["actions"]["hold"], staff["actions"]["printLabel"]) == (True, True)
    assert staff["hold"] is None
    assert (await viewerClient.get(f"{API}/rolls/999999")).status_code == 404


async def testAnEditIsReadLikeReceivingAndRecorded(
    staffClient: AsyncClient, adminClient: AsyncClient, stock: dict[str, int]
) -> None:
    response = await edit(
        staffClient,
        stock["S 1"],
        micron="20.25",
        millWeightKg="1,250.456 kg",
        locationCode=" C-07 ",
        remarks=None,
        treatment="corona",
    )
    assert response.status_code == 200, response.text
    detail = response.json()["data"]
    assert (detail["micron"], detail["millWeightKg"], detail["locationCode"]) == (
        "20.3",
        "1250.46",
        "C-07",
    )
    assert detail["version"] == 2
    latest = detail["history"][0]
    assert latest["kind"] == "edit"
    assert latest["summary"] == "Edited roll S 1: Micron, Weight (kg), Location"
    assert latest["changes"][-1] == {
        "field": "locationCode",
        "label": "Location",
        "kind": "text",
        "old": "A-01",
        "new": "C-07",
    }
    assert [change["label"] for change in latest["changes"]] == [
        "Micron",
        "Weight (kg)",
        "Location",
    ]
    audit = (await adminClient.get(f"{API}/audit", params={"entityType": "roll"})).json()["data"]
    assert [entry["action"] for entry in audit["items"]] == ["roll.edit"]


async def testAnEditNeedsTheCurrentVersion(staffClient: AsyncClient, stock: dict[str, int]) -> None:
    assert (await edit(staffClient, stock["S 1"], remarks="first")).status_code == 200
    stale = await edit(staffClient, stock["S 1"], version=1, remarks="second")
    assert (stale.status_code, stale.json()["data"]) == (409, {"version": 2})
    assert (await roll(staffClient, stock["S 1"]))["remarks"] == "first"


async def testUnchangedValuesSaveNothing(staffClient: AsyncClient, stock: dict[str, int]) -> None:
    response = await edit(staffClient, stock["S 1"], locationCode="A-01", micron="20.0")
    assert response.status_code == 200
    assert response.json()["data"]["version"] == 1
    assert [event["kind"] for event in response.json()["data"]["history"]] == ["inward"]


async def testBadValuesAreRefusedFieldByField(
    staffClient: AsyncClient, stock: dict[str, int]
) -> None:
    response = await edit(
        staffClient, stock["S 1"], micron="abc", film="Nope", millWeightKg=None, widthMm="-5"
    )
    assert response.status_code == 400
    assert fieldErrors(response) == {
        "micron": "Enter a number",
        "film": "Not in the film list",
        "millWeightKg": "Fill this in",
        "widthMm": "Must be more than 0",
    }
    empty = await staffClient.patch(f"{API}/rolls/{stock['S 1']}", json={"version": 1})
    assert empty.status_code == 400
    unknown = await edit(staffClient, stock["S 1"], status="dispatched")
    assert unknown.status_code == 400


async def testADashIsTypedTextInAnEdit(staffClient: AsyncClient, stock: dict[str, int]) -> None:
    response = await edit(staffClient, stock["S 1"], locationCode="-")
    assert response.json()["data"]["locationCode"] == "-"


async def testRollNumbersStayUnique(
    staffClient: AsyncClient, masters: dict[str, int], db: DbProbe, stock: dict[str, int]
) -> None:
    taken = await edit(staffClient, stock["S 2"], rollNo="s 1")
    assert taken.status_code == 400
    assert fieldErrors(taken)["rollNo"].startswith("Already received in IN-")
    renamed = await edit(staffClient, stock["S 2"], rollNo="S 20")
    assert renamed.json()["data"]["rollNo"] == "S 20"
    unused = await edit(staffClient, stock["S 1"], millRollNo="M1")
    assert fieldErrors(unused) == {
        "millRollNo": "This roll uses the mill's number. Change the roll no. instead"
    }
    await setSetting(db, "roll_number_mode", "own")
    await receive(staffClient, masters["mill"], "M 7,PET,,12,800,100,", "M 8,PET,,12,800,100,")
    own = await rollIds(db)
    rs7 = next(rollId for number, rollId in own.items() if number.startswith("RS"))
    fixed = await edit(staffClient, rs7, rollNo="RS 9")
    assert fieldErrors(fixed) == {
        "rollNo": "RollSync numbers can't be changed. Change the mill no. instead"
    }
    clash = await edit(staffClient, rs7, millRollNo="m8")
    assert clash.status_code == 400
    assert (await edit(staffClient, rs7, millRollNo=None)).json()["data"]["millRollNo"] is None


async def testARollOnHoldKeepsItsSpec(
    staffClient: AsyncClient, db: DbProbe, stock: dict[str, int]
) -> None:
    await db.execute("UPDATE rolls SET status = 'on_hold' WHERE id = $1", stock["S 1"])
    detail = await roll(staffClient, stock["S 1"])
    keys = {field["key"] for field in detail["actions"]["edit"]["fields"]}
    assert keys.isdisjoint({"rollNo", "film", "treatment", "micron", "widthMm"})
    locked = await edit(staffClient, stock["S 1"], film="PET", widthMm="900")
    assert fieldErrors(locked) == {
        "film": "Can't change this while the roll is on hold",
        "widthMm": "Can't change this while the roll is on hold",
    }
    moved = await edit(staffClient, stock["S 1"], locationCode="Z-1", scaleWeightKg="501")
    assert moved.status_code == 200


async def testClosedRollsNeedAnAdminAndAReason(
    staffClient: AsyncClient, adminClient: AsyncClient, stock: dict[str, int]
) -> None:
    opened = (await roll(staffClient, stock["S 3"]))["version"]
    await writeOff(adminClient, stock["S 3"], reason="Lost")
    # A screen opened before the write-off hears that the roll changed, not "admins only".
    stale = await edit(staffClient, stock["S 3"], remarks="found it", version=opened)
    assert stale.status_code == 409
    assert (await roll(staffClient, stock["S 3"]))["actions"]["edit"] is None
    refused = await edit(staffClient, stock["S 3"], remarks="found it")
    assert refused.status_code == 403
    rules = (await roll(adminClient, stock["S 3"]))["actions"]["edit"]
    assert rules["reasonRequired"] is True
    noReason = await edit(adminClient, stock["S 3"], remarks="found it")
    assert fieldErrors(noReason) == {"reason": "Say why"}
    done = await edit(adminClient, stock["S 3"], remarks="found it", reason="Typo at receipt")
    assert done.status_code == 200
    latest = done.json()["data"]["history"][0]
    assert latest["summary"] == "Edited roll S 3: Remarks. Reason: Typo at receipt"
    assert latest["reason"] == "Typo at receipt"
    assert latest["changes"][0]["kind"] == "text"
    audit = (await adminClient.get(f"{API}/audit", params={"entityType": "roll"})).json()["data"]
    assert [entry["reason"] for entry in audit["items"]] == ["Typo at receipt", "Lost"]


async def testAFilmNoLongerUsedMayStayButCantBeChosen(
    staffClient: AsyncClient, db: DbProbe, stock: dict[str, int]
) -> None:
    await db.execute("UPDATE films SET is_active = false WHERE name = 'BOPP'")
    kept = await edit(staffClient, stock["S 1"], film="BOPP", remarks="ok")
    assert kept.status_code == 200, kept.text
    chosen = await edit(staffClient, stock["S 3"], film="bopp")
    assert fieldErrors(chosen) == {"film": "This film is no longer used"}


async def testAScaleWeightRecordsWhoWeighedIt(
    staffClient: AsyncClient, staff: Any, stock: dict[str, int]
) -> None:
    weighed = (await edit(staffClient, stock["S 1"], scaleWeightKg="505.5")).json()["data"]
    assert (weighed["scaleWeightKg"], weighed["scaleWeighedBy"]["id"]) == ("505.50", staff.id)
    assert weighed["scaleWeighedAt"] is not None
    cleared = (await edit(staffClient, stock["S 1"], scaleWeightKg=None)).json()["data"]
    assert (cleared["scaleWeightKg"], cleared["scaleWeighedBy"], cleared["scaleWeighedAt"]) == (
        None,
        None,
        None,
    )


async def testWriteOffAndRestore(
    staffClient: AsyncClient, adminClient: AsyncClient, stock: dict[str, int]
) -> None:
    reasons = (await adminClient.get(f"{API}/rolls/write-off-reasons")).json()["data"]
    assert reasons == {
        "reasons": ["Damaged", "Lost", "Sample", "Returned to supplier", "Other"],
        "noteRequiredFor": ["Other"],
    }
    assert (await staffClient.get(f"{API}/rolls/write-off-reasons")).status_code == 403
    assert (await writeOff(staffClient, stock["S 1"], reason="Damaged")).status_code == 403
    unknown = await writeOff(adminClient, stock["S 1"], reason="Stolen")
    assert fieldErrors(unknown) == {"reason": "Choose a reason from the list"}
    noNote = await writeOff(adminClient, stock["S 1"], reason="other")
    assert fieldErrors(noNote) == {"note": "Say what happened"}
    done = await writeOff(adminClient, stock["S 1"], reason="damaged", note="Torn core")
    detail = done.json()["data"]
    assert (detail["status"], detail["version"]) == ("written_off", 2)
    assert detail["history"][0]["reason"] == "Damaged: Torn core"
    assert detail["actions"] == {**detail["actions"], "writeOff": False, "restore": True}
    again = await writeOff(adminClient, stock["S 1"], reason="Lost")
    assert again.json()["message"] == "Only an available or missing roll can be written off"
    stale = await adminClient.post(
        f"{API}/rolls/{stock['S 1']}/restore", json={"version": 1, "reason": "x"}
    )
    assert stale.status_code == 409
    restored = await adminClient.post(
        f"{API}/rolls/{stock['S 1']}/restore", json={"version": 2, "reason": "Found in bay C"}
    )
    events = restored.json()["data"]["history"]
    assert [event["kind"] for event in events] == ["restore", "write_off", "inward"]
    assert restored.json()["data"]["status"] == "available"
    notWrittenOff = await adminClient.post(
        f"{API}/rolls/{stock['S 1']}/restore", json={"version": 3, "reason": "again"}
    )
    assert notWrittenOff.json()["message"] == "Only a written-off roll can be restored"


async def testARollOnHoldCantBeWrittenOff(
    adminClient: AsyncClient, db: DbProbe, stock: dict[str, int]
) -> None:
    await db.execute("UPDATE rolls SET status = 'on_hold' WHERE id = $1", stock["S 2"])
    assert (await roll(adminClient, stock["S 2"]))["actions"]["writeOff"] is False
    assert (await writeOff(adminClient, stock["S 2"], reason="Lost")).status_code == 400


async def testTheMasterExportHasEveryMatchingRoll(
    viewerClient: AsyncClient, adminClient: AsyncClient, stock: dict[str, int]
) -> None:
    await writeOff(adminClient, stock["S 3"], reason="Sample")
    response = await viewerClient.get(
        f"{API}/reports/master.xlsx", params={"tab": "written_off", "film": "PET"}
    )
    assert response.status_code == 200
    assert response.headers["content-type"].endswith("spreadsheetml.sheet")
    assert 'filename="rollsync-master-' in response.headers["content-disposition"]
    sheet = load_workbook(io.BytesIO(response.content)).active
    rows = [[cell.value for cell in row] for row in sheet.iter_rows()]
    assert rows[0][:3] == ["Roll no.", "Mill no.", "Film"]
    assert len(rows) == 2
    exported = dict(zip(rows[0], rows[1], strict=True))
    assert (exported["Roll no."], exported["Status"], exported["Supplier"]) == (
        "S 3",
        "Written off",
        "Mill A",
    )
    assert exported["Mill weight (kg)"] == 300
    everything = await viewerClient.get(
        f"{API}/reports/master.xlsx", params={"sort": "rollNo", "order": "asc"}
    )
    allRows = list(load_workbook(io.BytesIO(everything.content)).active.iter_rows(values_only=True))
    assert [row[0] for row in allRows[1:]] == ["S 1", "S 2"]
    reversed = await viewerClient.get(
        f"{API}/reports/master.xlsx",
        params={"receivedFrom": "2026-02-01", "receivedTo": "2026-01-01"},
    )
    assert reversed.status_code == 400


async def testAnExportBiggerThanASheetIsRefused(
    viewerClient: AsyncClient, stock: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.services.service_reports.SHEET_MAX_ROWS", 2)
    response = await viewerClient.get(f"{API}/reports/master.xlsx")
    assert response.status_code == 400
    assert response.json()["message"] == (
        "3 rolls match, more than a download can hold (2). Narrow the filters"
    )
    assert response.json()["data"] == {"total": 3, "maxRows": 2}
    narrowed = await viewerClient.get(f"{API}/reports/master.xlsx", params={"film": "PET"})
    assert narrowed.status_code == 200


@pytest.mark.parametrize(
    ("path", "params"),
    [
        ("/rolls/99999999999999999999", {}),
        ("/rolls", {"supplierId": "99999999999999999999"}),
        ("/rolls", {"micron": "1e400"}),
        ("/rolls", {"search": "a\x00b"}),
        ("/rolls", {"film": "a\x00b"}),
        ("/rolls/by-number", {"number": "a\x00b"}),
        ("/inwards/99999999999999999999", {}),
        ("/reports/master.xlsx", {"supplierId": "99999999999999999999"}),
    ],
)
async def testValuesTheDatabaseCanNotHoldAreRefused(
    adminClient: AsyncClient, stock: dict[str, int], path: str, params: dict[str, str]
) -> None:
    response = await adminClient.get(f"{API}{path}", params=params)
    assert (response.status_code, response.json()["code"]) == (400, "VALIDATION_ERROR")


def kgOf(page: dict[str, Any]) -> Decimal:
    return Decimal(page["totalKg"])


async def testTheListGivesTheKgOfEveryRollInTheTab(
    staffClient: AsyncClient, adminClient: AsyncClient, stock: dict[str, int]
) -> None:
    assert kgOf(await listRolls(staffClient)) == Decimal("1310.50")
    # Every page of the tab counts, not only the one shown.
    assert kgOf(await listRolls(staffClient, limit=1, page=2)) == Decimal("1310.50")
    assert kgOf(await listRolls(staffClient, film="PET")) == Decimal("300.00")
    assert (await writeOff(adminClient, stock["S 3"], reason="Damaged")).status_code == 200
    assert kgOf(await listRolls(staffClient)) == Decimal("1010.50")
    assert kgOf(await listRolls(staffClient, tab="written_off")) == Decimal("300.00")
    assert kgOf(await listRolls(staffClient, tab="dispatched")) == 0


async def testAWeighedRollShowsHowFarItIsFromTheMillWeight(
    staffClient: AsyncClient, db: DbProbe, stock: dict[str, int]
) -> None:
    await setSetting(db, SETTING_RECEIPT_WEIGHT_WARN_PCT, 1)
    assert (await roll(staffClient, stock["S 1"]))["scaleCheck"] is None

    heavier = (await edit(staffClient, stock["S 1"], scaleWeightKg="505.5")).json()["data"]
    check = heavier["scaleCheck"]
    assert Decimal(check["expectedKg"]) == Decimal("500.00")
    assert Decimal(check["differenceKg"]) == Decimal("5.50")
    assert (Decimal(check["percent"]), Decimal(check["limitPct"])) == (Decimal("1.1"), Decimal(1))
    assert check["beyondLimit"] is True

    lighter = (await edit(staffClient, stock["S 1"], scaleWeightKg="497")).json()["data"]
    check = lighter["scaleCheck"]
    assert Decimal(check["differenceKg"]) == Decimal("-3.00")
    assert (Decimal(check["percent"]), check["beyondLimit"]) == (Decimal("0.6"), False)

    cleared = (await edit(staffClient, stock["S 1"], scaleWeightKg=None)).json()["data"]
    assert cleared["scaleCheck"] is None
