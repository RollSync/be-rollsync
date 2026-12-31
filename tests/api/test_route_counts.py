# Stock counts through the API: one open count, blind counting, each scan's
# answer and its safe retry, closing (the variance and its email), approval
# (missing, written off, moved, restored; held rolls released first; rolls
# that changed since close refused), recounts, cancelling, the workbook and
# who may do what.

import uuid
from typing import Any

import pytest
from httpx import AsyncClient, Response

from tests.api.test_route_rolls import ROWS, receive, roll, rollIds
from tests.support.accounts import DbProbe
from tests.support.dispatch import madeDispatch
from tests.support.holds import hold, madeHold

COUNTS = "/api/v1/stock-counts"
SAME_SPEC = "S 4,BOPP,Corona,20,1000,505,A-02"
XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@pytest.fixture
async def stock(staffClient: AsyncClient, masters: dict[str, int], db: DbProbe) -> dict[str, int]:
    await receive(staffClient, masters["mill"], *ROWS, SAME_SPEC)
    return await rollIds(db)


async def start(client: AsyncClient, **scope: Any) -> Response:
    body = {"clientRequestId": str(uuid.uuid4()), "scope": scope}
    return await client.post(COUNTS, json=body)


async def started(client: AsyncClient, **scope: Any) -> dict[str, Any]:
    response = await start(client, **scope)
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


async def count(client: AsyncClient, countId: int) -> dict[str, Any]:
    response = await client.get(f"{COUNTS}/{countId}")
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


async def counted(client: AsyncClient, countId: int, code: str, **body: Any) -> dict[str, Any]:
    payload = {"clientScanId": str(uuid.uuid4()), "code": code} | body
    response = await client.post(f"{COUNTS}/{countId}/scans", json=payload)
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


async def close(client: AsyncClient, countId: int) -> Response:
    version = (await count(client, countId))["version"]
    return await client.post(f"{COUNTS}/{countId}/close", json={"version": version})


# result -> roll numbers (or codes), for every row of the count.
async def variance(client: AsyncClient, countId: int) -> dict[str, list[str]]:
    response = await client.get(f"{COUNTS}/{countId}/results", params={"pageSize": 100})
    assert response.status_code == 200, response.text
    found: dict[str, list[str]] = {}
    matched = await client.get(f"{COUNTS}/{countId}/results", params={"result": "matched"})
    for row in response.json()["data"]["items"] + matched.json()["data"]["items"]:
        found.setdefault(row["result"], []).append(row["rollNo"] or row["code"])
    return {result: sorted(names) for result, names in found.items()}


async def resultIds(client: AsyncClient, countId: int) -> dict[str, int]:
    response = await client.get(f"{COUNTS}/{countId}/results")
    return {row["rollNo"] or row["code"]: row["id"] for row in response.json()["data"]["items"]}


async def approve(client: AsyncClient, countId: int, decisions: list[dict[str, Any]]) -> Response:
    version = (await count(client, countId))["version"]
    body = {"version": version, "decisions": decisions}
    return await client.post(f"{COUNTS}/{countId}/approve", json=body)


async def testACountFindsWhatIsMissingMisplacedAndUnknown(
    staffClient: AsyncClient,
    adminClient: AsyncClient,
    stock: dict[str, int],
    db: DbProbe,
) -> None:
    made = await started(staffClient)
    assert (made["status"], made["scope"]["text"], made["isBlind"]) == (
        "open",
        "Whole warehouse",
        True,
    )
    first = await counted(staffClient, made["id"], "s 1", location="a-01")
    assert (first["scan"]["kind"], first["scan"]["note"], first["myScans"]) == ("counted", None, 1)
    repeat = await counted(staffClient, made["id"], "S 1", location="A-01")
    assert (repeat["scan"]["kind"], repeat["myScans"]) == ("repeat", 1)
    moved = await counted(staffClient, made["id"], "S 3", location="A-09")
    assert moved["scan"]["note"] == "System says B-02. Still counted here."
    unknown = await counted(adminClient, made["id"], "XYZ-1")
    assert unknown["scan"]["kind"] == "unknown"
    await counted(adminClient, made["id"], "xyz-1")
    mine = await staffClient.get(f"{COUNTS}/{made['id']}/my-scans")
    assert mine.json()["data"]["total"] == 3
    live = (await staffClient.get(f"{COUNTS}/{made['id']}")).json()["data"]
    assert (live["scanned"], live["myScans"]) == (3, 2)
    listed = (await staffClient.get(COUNTS)).json()["data"]["items"]
    assert listed[0]["scanned"] == 3
    closed = await close(staffClient, made["id"])
    assert closed.status_code == 200, closed.text
    detail = closed.json()["data"]
    assert detail["status"] == "closed"
    assert detail["totals"] == {
        "expected": 4,
        "matched": 1,
        "wrongLocation": 1,
        "missing": 2,
        "leftDuringCount": 0,
        "unexpected": 1,
    }
    assert await variance(staffClient, made["id"]) == {
        "matched": ["S 1"],
        "wrong_location": ["S 3"],
        "missing": ["S 2", "S 4"],
        "unexpected": ["XYZ-1"],
    }
    kinds = await db.fetch("SELECT kind FROM notification_outbox")
    assert {row["kind"] for row in kinds} == {"count_waiting"}
    assert (await roll(staffClient, stock["S 2"]))["status"] == "available"


async def testApprovalFixesTheStockThroughTheStateMachine(
    staffClient: AsyncClient,
    adminClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
    db: DbProbe,
) -> None:
    held = await madeHold(staffClient, customers["prime"], [stock["S 4"]])
    made = await started(staffClient)
    await counted(staffClient, made["id"], "S 1", location="A-01")
    await counted(staffClient, made["id"], "S 3", location="A-09")
    await close(staffClient, made["id"])
    rows = await resultIds(staffClient, made["id"])
    assert (await approve(staffClient, made["id"], [])).status_code == 403
    wrongFit = await approve(
        adminClient, made["id"], [{"resultId": rows["S 3"], "decision": "write_off"}]
    )
    assert wrongFit.status_code == 400
    response = await approve(
        adminClient, made["id"], [{"resultId": rows["S 2"], "decision": "write_off"}]
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["status"] == "approved"
    assert (await roll(staffClient, stock["S 2"]))["status"] == "written_off"
    assert (await roll(staffClient, stock["S 4"]))["status"] == "missing"
    moved = await roll(staffClient, stock["S 3"])
    assert moved["locationCode"] == "A-09"
    latest = moved["history"][0]
    assert (latest["kind"], latest["reason"]) == ("edit", f"Stock count {made['countNo']}")
    assert [(item["label"], item["old"], item["new"]) for item in latest["changes"]] == [
        ("Location", "B-02", "A-09")
    ]
    assert (await hold(staffClient, held["id"]))["status"] == "closed"
    moves = await db.fetch("SELECT type FROM roll_movements WHERE count_id = $1", made["id"])
    assert sorted(row["type"] for row in moves) == ["mark_missing", "write_off"]
    decided = await staffClient.get(f"{COUNTS}/{made['id']}/results")
    decisions = {row["rollNo"]: row["decision"] for row in decided.json()["data"]["items"]}
    assert decisions == {"S 2": "write_off", "S 3": "update_location", "S 4": "mark_missing"}


async def testARollThatChangedSinceCloseMustTakeNoChange(
    staffClient: AsyncClient,
    adminClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
) -> None:
    made = await started(staffClient, location="A")
    await counted(staffClient, made["id"], "S 4", location="A-02")
    await close(staffClient, made["id"])
    await madeHold(staffClient, customers["prime"], [stock["S 1"]])
    rows = await resultIds(staffClient, made["id"])
    refused = await approve(adminClient, made["id"], [])
    assert refused.status_code == 400
    assert "S 1" in refused.json()["message"]
    kept = await approve(
        adminClient, made["id"], [{"resultId": rows["S 1"], "decision": "no_change"}]
    )
    assert kept.status_code == 200, kept.text
    assert (await roll(staffClient, stock["S 1"]))["status"] == "on_hold"


async def testARollDispatchedAfterItWasCountedLeftDuringTheCount(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int], db: DbProbe
) -> None:
    made = await started(staffClient, film="BOPP")
    await counted(staffClient, made["id"], "S 1", location="A-01")
    await db.execute("UPDATE stock_count_lines SET scanned_at = now() - interval '1 minute'")
    await madeDispatch(staffClient, customers["prime"], [stock["S 1"]])
    await close(staffClient, made["id"])
    found = await variance(staffClient, made["id"])
    assert found == {"left_during_count": ["S 1"], "missing": ["S 2", "S 4"]}


async def testOneCountIsOpenAtATimeAndBlindCountsHideTheExpected(
    staffClient: AsyncClient, adminClient: AsyncClient, stock: dict[str, int]
) -> None:
    made = await started(staffClient, location="A")
    assert made["scope"]["text"] == "Bay A"
    assert made["expected"] is None
    assert (await count(adminClient, made["id"]))["expected"] == 2
    expected = await staffClient.get(f"{COUNTS}/expected", params={"location": "B"})
    assert expected.json()["data"]["rolls"] == 1
    unread = await staffClient.get(f"{COUNTS}/expected", params={"micron": "abc"})
    assert unread.status_code == 400
    assert [error["reason"] for error in unread.json()["data"]["errors"]] == ["Enter a number"]
    again = await start(staffClient)
    assert again.status_code == 400
    assert made["countNo"] in again.json()["message"]
    unknownFilm = await start(staffClient, film="Nylon")
    assert unknownFilm.status_code == 400
    current = await staffClient.get(f"{COUNTS}/current")
    assert current.json()["data"]["count"]["id"] == made["id"]
    options = await staffClient.get(f"{COUNTS}/scope-options")
    assert options.json()["data"]["locations"] == ["A-01", "A-02", "B-02"]
    nothing = await close(staffClient, made["id"])
    assert nothing.status_code == 400


async def testRecountChecksTheChosenRollsInANewCount(
    staffClient: AsyncClient, adminClient: AsyncClient, stock: dict[str, int]
) -> None:
    made = await started(staffClient)
    await counted(staffClient, made["id"], "S 1", location="A-01")
    await counted(staffClient, made["id"], "NOPE")
    await close(staffClient, made["id"])
    rows = await resultIds(staffClient, made["id"])
    onlyUnknown = await adminClient.post(
        f"{COUNTS}/{made['id']}/recount", json={"resultIds": [rows["NOPE"]]}
    )
    assert onlyUnknown.status_code == 400
    response = await adminClient.post(
        f"{COUNTS}/{made['id']}/recount", json={"resultIds": [rows["S 2"], rows["S 4"]]}
    )
    assert response.status_code == 200, response.text
    recount = response.json()["data"]
    assert recount["recountOf"] == {"id": made["id"], "countNo": made["countNo"]}
    assert (recount["scope"]["text"], recount["expected"]) == (f"Recount of {made['countNo']}", 2)
    await counted(staffClient, recount["id"], "S 2")
    await counted(staffClient, recount["id"], "S 4")
    await close(staffClient, recount["id"])
    assert await variance(staffClient, recount["id"]) == {"matched": ["S 2", "S 4"]}


async def testCancellingChangesNothingAndStaffCantCancel(
    staffClient: AsyncClient, adminClient: AsyncClient, stock: dict[str, int]
) -> None:
    made = await started(staffClient)
    body = {"version": made["version"], "reason": "Started by mistake"}
    assert (await staffClient.post(f"{COUNTS}/{made['id']}/cancel", json=body)).status_code == 403
    cancelled = await adminClient.post(f"{COUNTS}/{made['id']}/cancel", json=body)
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["data"]["status"] == "cancelled"
    late = await staffClient.post(
        f"{COUNTS}/{made['id']}/scans", json={"clientScanId": str(uuid.uuid4()), "code": "S 1"}
    )
    assert late.status_code == 400
    listed = await staffClient.get(COUNTS, params={"status": "cancelled"})
    assert [item["id"] for item in listed.json()["data"]["items"]] == [made["id"]]


async def testTheDifferencesDownloadAsAWorkbookAndViewersSeeNoCounts(
    staffClient: AsyncClient, viewerClient: AsyncClient, stock: dict[str, int]
) -> None:
    made = await started(staffClient)
    await counted(staffClient, made["id"], "S 1", location="A-01")
    await close(staffClient, made["id"])
    response = await staffClient.get(f"{COUNTS}/{made['id']}/results.xlsx")
    assert response.status_code == 200
    assert response.headers["content-type"] == XLSX_MEDIA_TYPE
    assert made["countNo"] in response.headers["content-disposition"]
    assert (await start(viewerClient)).status_code == 403
    for path in ("", f"/{made['id']}", f"/{made['id']}/results", f"/{made['id']}/results.xlsx"):
        assert (await viewerClient.get(f"{COUNTS}{path}")).status_code == 403
