# Changing a received delivery through the API: correcting its details,
# cancelling it while none of its rolls has moved, downloading its original
# file, and the blank delivery template.

import io
from datetime import timedelta
from typing import Any

from httpx import AsyncClient, Response
from openpyxl import load_workbook

from tests.api.test_route_inwards import (
    API,
    GOOD_ROWS,
    TODAY,
    confirm,
    csvOf,
    draftOf,
    setSetting,
    upload,
)
from tests.support.accounts import DbProbe
from tests.support.loads import madeLoad, scanned


async def receive(
    client: AsyncClient, supplier: int, rows: list[str] = GOOD_ROWS, **details: str
) -> dict[str, Any]:
    draft = await draftOf(client, supplier, csvOf(*rows), **details)
    response = await confirm(client, draft["id"])
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


async def inward(client: AsyncClient, inwardId: int) -> dict[str, Any]:
    response = await client.get(f"{API}/inwards/{inwardId}")
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


async def editDetails(client: AsyncClient, inwardId: int, **body: Any) -> Response:
    body.setdefault("version", (await inward(client, inwardId))["version"])
    return await client.patch(f"{API}/inwards/{inwardId}", json=body)


async def cancel(client: AsyncClient, inwardId: int, reason: str = "Wrong file") -> Response:
    return await client.post(f"{API}/inwards/{inwardId}/cancel", json={"reason": reason})


def fieldErrors(response: Response) -> dict[str, str]:
    return {error["field"]: error["reason"] for error in response.json()["data"]["errors"]}


async def testADeliveryShowsWhatTheCallerMayChange(
    staffClient: AsyncClient,
    adminClient: AsyncClient,
    viewerClient: AsyncClient,
    masters: dict[str, int],
) -> None:
    received = await receive(staffClient, masters["mill"])
    assert received["version"] == 1
    assert received["actions"] == {
        "edit": True,
        "cancel": False,
        "touchedRolls": None,
        "reconcile": True,
    }
    assert received["reconStatus"] == "none"
    assert (await inward(adminClient, received["id"]))["actions"] == {
        "edit": True,
        "cancel": True,
        "touchedRolls": 0,
        "reconcile": True,
    }
    viewer = (await inward(viewerClient, received["id"]))["actions"]
    assert viewer == {"edit": False, "cancel": False, "touchedRolls": None, "reconcile": False}


async def testCorrectingTheDetails(
    staffClient: AsyncClient, adminClient: AsyncClient, masters: dict[str, int]
) -> None:
    received = await receive(staffClient, masters["mill"])
    yesterday = str(TODAY - timedelta(days=1))
    response = await editDetails(
        staffClient,
        received["id"],
        supplierInvoiceNo=" INV-78 ",
        receivedOn=yesterday,
        supplierId=masters["other"],
    )
    assert response.status_code == 200, response.text
    edited = response.json()["data"]
    assert (edited["supplierInvoiceNo"], edited["receivedOn"], edited["version"]) == (
        "INV-78",
        yesterday,
        2,
    )
    assert edited["supplier"]["name"] == "Mill B"
    audit = await adminClient.get(f"{API}/audit", params={"entityType": "inward"})
    latest = audit.json()["data"]["items"][0]
    assert latest["action"] == "inward.edit"
    assert latest["summary"].endswith(": supplier, invoice no., received date")
    stale = await editDetails(staffClient, received["id"], version=1, supplierInvoiceNo="X")
    assert (stale.status_code, stale.json()["data"]) == (409, {"version": 2})
    same = await editDetails(staffClient, received["id"], supplierInvoiceNo="INV-78")
    assert same.json()["data"]["version"] == 2


async def testBadDetailsAreRefused(staffClient: AsyncClient, masters: dict[str, int]) -> None:
    received = await receive(staffClient, masters["mill"])
    future = str(TODAY + timedelta(days=1))
    response = await editDetails(
        staffClient, received["id"], receivedOn=future, supplierId=masters["closed"]
    )
    assert response.status_code == 400
    assert fieldErrors(response) == {
        "supplierId": "This supplier is no longer active",
        "receivedOn": "Can't be in the future",
    }
    nothing = await staffClient.patch(f"{API}/inwards/{received['id']}", json={"version": 1})
    assert nothing.status_code == 400
    missing = await staffClient.patch(
        f"{API}/inwards/999999", json={"version": 1, "receivedOn": future}
    )
    assert missing.status_code == 404


async def testANewSupplierMustNotRepeatItsRollNumbers(
    staffClient: AsyncClient, masters: dict[str, int], db: DbProbe
) -> None:
    await setSetting(db, "roll_number_mode", "own")
    earlier = await receive(staffClient, masters["other"], ["M1,PET,,12,800,,300,,,"])
    later = await receive(staffClient, masters["mill"], ["m 1,PET,,12,800,,300,,,"])
    clash = await editDetails(staffClient, later["id"], supplierId=masters["other"])
    assert fieldErrors(clash) == {
        "supplierId": f"A roll of this delivery has the same number as one in {earlier['inwardNo']}"
    }


async def testCancellingRemovesTheRolls(
    staffClient: AsyncClient, adminClient: AsyncClient, masters: dict[str, int], db: DbProbe
) -> None:
    received = await receive(staffClient, masters["mill"])
    assert (await cancel(staffClient, received["id"])).status_code == 403
    response = await cancel(adminClient, received["id"], " Uploaded twice ")
    assert response.status_code == 200, response.text
    cancelled = response.json()["data"]
    assert (cancelled["status"], cancelled["cancelReason"], cancelled["version"]) == (
        "cancelled",
        "Uploaded twice",
        2,
    )
    assert cancelled["cancelledBy"]["fullName"]
    assert cancelled["actions"] == {
        "edit": False,
        "cancel": False,
        "touchedRolls": None,
        "reconcile": False,
    }
    assert await db.fetchval("SELECT count(*) FROM rolls") == 0
    again = await cancel(adminClient, received["id"])
    assert again.json()["message"] == "This inward is cancelled"
    edited = await editDetails(adminClient, received["id"], supplierInvoiceNo="X")
    assert edited.json()["message"] == "This inward is cancelled"
    audit = await adminClient.get(f"{API}/audit", params={"entityType": "inward"})
    latest = audit.json()["data"]["items"][0]
    assert (
        latest["summary"] == f"Cancelled {received['inwardNo']}, removing 3 rolls: Uploaded twice"
    )
    assert latest["reason"] == "Uploaded twice"
    redo = await receive(staffClient, masters["mill"])
    assert redo["rollCount"] == 3


async def testAnInwardWhoseRollsMovedCanNotBeCancelled(
    staffClient: AsyncClient, adminClient: AsyncClient, masters: dict[str, int], db: DbProbe
) -> None:
    received = await receive(staffClient, masters["mill"])
    rollId = await db.fetchval("SELECT id FROM rolls WHERE roll_no = 'S1'")
    writeOff = await adminClient.post(
        f"{API}/rolls/{rollId}/write-off", json={"version": 1, "reason": "Lost"}
    )
    assert writeOff.status_code == 200
    actions = (await inward(adminClient, received["id"]))["actions"]
    assert actions == {"edit": True, "cancel": False, "touchedRolls": 1, "reconcile": True}
    refused = await cancel(adminClient, received["id"])
    assert refused.status_code == 400
    assert refused.json()["message"] == (
        "1 roll has moved, or was offered, loaded or counted, so this inward can't be cancelled"
    )
    assert refused.json()["data"] == {"touchedRolls": 1}
    await adminClient.post(f"{API}/rolls/{rollId}/restore", json={"version": 2, "reason": "Found"})
    stillMoved = await cancel(adminClient, received["id"])
    assert stillMoved.status_code == 400


async def testACancelNeedsAReason(adminClient: AsyncClient, masters: dict[str, int]) -> None:
    received = await receive(adminClient, masters["mill"])
    assert (await cancel(adminClient, received["id"], "  ")).status_code == 400


async def testTheOriginalFileCanBeDownloaded(
    staffClient: AsyncClient, viewerClient: AsyncClient, masters: dict[str, int], db: DbProbe
) -> None:
    content = csvOf(*GOOD_ROWS)
    received = await receive(staffClient, masters["mill"])
    response = await viewerClient.get(f"{API}/inwards/{received['id']}/file")
    assert response.status_code == 200
    assert response.content == content
    assert response.headers["content-type"].startswith("text/csv")
    assert response.headers["content-disposition"] == 'attachment; filename="slip.csv"'
    await db.execute(
        "UPDATE inwards SET source_file_key = 'inwards/gone.csv' WHERE id = $1", received["id"]
    )
    gone = await viewerClient.get(f"{API}/inwards/{received['id']}/file")
    assert gone.status_code == 404
    await db.execute("UPDATE inwards SET source_file_key = NULL WHERE id = $1", received["id"])
    none = await viewerClient.get(f"{API}/inwards/{received['id']}/file")
    assert (none.status_code, none.json()["message"]) == (404, "This inward has no original file")


async def testTheTemplateReadsBackAsADelivery(
    staffClient: AsyncClient, viewerClient: AsyncClient, masters: dict[str, int]
) -> None:
    assert (await viewerClient.get(f"{API}/inwards/template.xlsx")).status_code == 403
    response = await staffClient.get(f"{API}/inwards/template.xlsx")
    assert response.status_code == 200
    assert "rollsync-delivery-template.xlsx" in response.headers["content-disposition"]
    workbook = load_workbook(io.BytesIO(response.content))
    sheet = workbook.active
    headers = [cell.value for cell in next(sheet.iter_rows(max_row=1))]
    assert headers[:2] == ["Roll no.", "Film"]
    sheet.append(["T1", "BOPP", "Corona", 20, 1000, None, 500])
    filled = io.BytesIO()
    workbook.save(filled)
    uploaded = await upload(staffClient, masters["mill"], filled.getvalue(), name="t.xlsx")
    assert uploaded.status_code == 200, uploaded.text
    draft = uploaded.json()["data"]
    assert (draft["rowCount"], draft["problemRows"]) == (1, 0)


async def testAnInwardWithARollScannedOnALoadingListCanNotBeCancelled(
    staffClient: AsyncClient,
    adminClient: AsyncClient,
    masters: dict[str, int],
    customers: dict[str, int],
) -> None:
    received = await receive(staffClient, masters["mill"])
    made = await madeLoad(staffClient, customerId=customers["prime"])
    await scanned(staffClient, made["id"], "S1")
    actions = (await inward(adminClient, received["id"]))["actions"]
    assert actions["touchedRolls"] == 1
    assert (await cancel(adminClient, received["id"])).status_code == 400
