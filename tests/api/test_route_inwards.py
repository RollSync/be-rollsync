# Receiving stock from a delivery file, end to end through the API: upload,
# review, fixes, Confirm, and the inwards it makes.

import io
import json
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient, Response
from openpyxl import Workbook

from app.core.config import Settings
from app.pkg.utils.time import todayIn
from tests.support.accounts import DbProbe

API = "/api/v1"
TODAY = todayIn(ZoneInfo("Asia/Kolkata"))
HEADER = "Roll No,Film,Treatment,Mic,Width,Length,Net Wt,Core,Scale Wt,Batch"
GOOD_ROWS = [
    "S1,BOPP,Corona,20,1000,,500,,,B7",
    "S2,-,-,-,1200,,510.5,,,-",
    "S3,PET,,12,800,,300,,,",
]


def csvOf(*rows: str, header: str = HEADER) -> bytes:
    return ("\n".join([header, *rows]) + "\n").encode()


@pytest.fixture
async def masters(db: DbProbe) -> dict[str, int]:
    await db.execute(
        "INSERT INTO films (name, density_g_cm3) VALUES ('BOPP', 0.905), ('PET', NULL)"
    )
    await db.execute("INSERT INTO treatments (name) VALUES ('Corona')")
    mill = await db.fetchval("INSERT INTO suppliers (name) VALUES ('Mill A') RETURNING id")
    other = await db.fetchval("INSERT INTO suppliers (name) VALUES ('Mill B') RETURNING id")
    closed = await db.fetchval(
        "INSERT INTO suppliers (name, is_active) VALUES ('Old Mill', false) RETURNING id"
    )
    return {"mill": mill, "other": other, "closed": closed}


async def setSetting(db: DbProbe, key: str, value: Any) -> None:
    await db.execute(
        "UPDATE app_settings SET value = $2::jsonb WHERE key = $1", key, json.dumps(value)
    )


def detailsFor(supplier: int, **changes: str) -> dict[str, str]:
    return {
        "supplierId": str(supplier),
        "supplierInvoiceNo": "INV-77",
        "supplierInvoiceDate": str(TODAY - timedelta(days=2)),
        "receivedOn": str(TODAY),
        "millWeightBasis": "net",
    } | changes


async def upload(
    client: AsyncClient, supplier: int, content: bytes, name: str = "slip.csv", **details: str
) -> Response:
    return await client.post(
        f"{API}/inwards/drafts",
        data=detailsFor(supplier, **details),
        files={"file": (name, content, "application/octet-stream")},
    )


async def draftOf(
    client: AsyncClient, supplier: int, content: bytes, **details: str
) -> dict[str, Any]:
    response = await upload(client, supplier, content, **details)
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


async def rowsOf(client: AsyncClient, draftId: int, view: str = "all") -> list[dict[str, Any]]:
    response = await client.get(f"{API}/inwards/drafts/{draftId}/rows", params={"view": view})
    assert response.status_code == 200, response.text
    items: list[dict[str, Any]] = response.json()["data"]["items"]
    return items


async def confirm(client: AsyncClient, draftId: int, **body: Any) -> Response:
    payload = {"draftId": draftId, "clientRequestId": str(uuid.uuid4())} | body
    return await client.post(f"{API}/inwards", json=payload)


def messages(row: dict[str, Any], kind: str = "problems") -> list[tuple[str, str]]:
    return [(note["field"], note["message"]) for note in row[kind]]


# What the file store holds under key, or None.
def storedBytes(settings: Settings, key: str) -> bytes | None:
    path = Path(settings.localFilesDir) / key
    return path.read_bytes() if path.exists() else None


def storedFiles(settings: Settings) -> list[Path]:
    root = Path(settings.localFilesDir)
    return [path for path in root.rglob("*") if path.is_file()] if root.exists() else []


async def testUploadRulesFollowTheSettings(staffClient: AsyncClient, db: DbProbe) -> None:
    rules = (await staffClient.get(f"{API}/inwards/upload-rules")).json()["data"]
    assert (rules["maxUploadMb"], rules["maxRows"], rules["fileTypes"]) == (
        15,
        5000,
        [".xlsx", ".csv"],
    )
    assert rules["rollNumberMode"] == "mill"
    assert rules["timezone"] == "Asia/Kolkata"
    required = {column["key"] for column in rules["columns"] if column["required"]}
    assert required == {"rollNo", "film", "micron", "widthMm", "millWeightKg"}
    kinds = {column["key"]: column["kind"] for column in rules["columns"]}
    assert (kinds["rollNo"], kinds["micron"], kinds["film"]) == ("text", "number", "film")
    await setSetting(db, "roll_number_mode", "own")
    rules = (await staffClient.get(f"{API}/inwards/upload-rules")).json()["data"]
    assert "rollNo" not in {column["key"] for column in rules["columns"] if column["required"]}


async def testViewersCanReadInwardsButNotReceive(
    viewerClient: AsyncClient, masters: dict[str, int]
) -> None:
    assert (await viewerClient.get(f"{API}/inwards/upload-rules")).status_code == 403
    assert (await upload(viewerClient, masters["mill"], csvOf(*GOOD_ROWS))).status_code == 403
    assert (await viewerClient.get(f"{API}/inwards/drafts")).status_code == 403
    assert (await viewerClient.get(f"{API}/inwards")).status_code == 200


async def testReceiveADeliveryFromCsv(
    staffClient: AsyncClient, db: DbProbe, masters: dict[str, int], settings: Settings
) -> None:
    draft = await draftOf(staffClient, masters["mill"], csvOf(*GOOD_ROWS))
    assert draft["status"] == "ready"
    assert (draft["rowCount"], draft["problemRows"], draft["warningRows"]) == (3, 0, 0)
    assert (draft["unweighedRows"], draft["totalMillWeightKg"]) == (3, "1310.50")
    assert draft["supplier"] == {"id": masters["mill"], "name": "Mill A"}
    assert (draft["sameFile"], draft["sameInvoice"]) == (None, None)
    rows = await rowsOf(staffClient, draft["id"])
    assert [row["rowNo"] for row in rows] == [2, 3, 4]
    assert (rows[1]["film"], rows[1]["treatment"], rows[1]["micron"]) == ("BOPP", "Corona", "20")
    assert rows[1]["filled"] == ["film", "micron", "supplierRollNo", "treatment"]

    clientRequestId = str(uuid.uuid4())
    confirmed = await confirm(staffClient, draft["id"], clientRequestId=clientRequestId)
    assert confirmed.status_code == 200, confirmed.text
    inward = confirmed.json()["data"]
    assert (inward["inwardNo"], inward["rollCount"], inward["totalMillWeightKg"]) == (
        "IN-000001",
        3,
        "1310.50",
    )
    assert (inward["fileName"], inward["source"], inward["status"]) == (
        "slip.csv",
        "excel",
        "confirmed",
    )
    again = await confirm(staffClient, draft["id"], clientRequestId=clientRequestId)
    assert again.json()["data"]["id"] == inward["id"]

    rolls = await db.fetch(
        "SELECT roll_no, roll_no_source, mill_roll_no, film, treatment, micron, width_mm, "
        "mill_weight_kg, mill_weight_basis, supplier_roll_no, status FROM rolls ORDER BY id"
    )
    assert [tuple(roll.values()) for roll in rolls][1] == (
        "S2",
        "mill",
        None,
        "BOPP",
        "Corona",
        20,
        1200,
        510.5,
        "net",
        "B7",
        "available",
    )
    movements = await db.fetch("SELECT type, from_status, to_status, inward_id FROM roll_movements")
    assert {tuple(row.values()) for row in movements} == {
        ("inward", None, "available", inward["id"])
    }
    assert len(movements) == 3
    audit = await db.fetch(
        "SELECT action, entity_type, entity_id, summary FROM audit_log WHERE entity_type = 'inward'"
    )
    assert [tuple(row.values()) for row in audit] == [
        ("inward.create", "inward", inward["id"], "Received IN-000001: 3 rolls from Mill A")
    ]
    assert await db.fetchval("SELECT count(*) FROM inward_drafts") == 0
    key = await db.fetchval("SELECT source_file_key FROM inwards")
    assert storedBytes(settings, key) == csvOf(*GOOD_ROWS)
    assert (await staffClient.get(f"{API}/inwards/drafts/{draft['id']}")).status_code == 404

    listed = (await staffClient.get(f"{API}/inwards", params={"search": "inv-7"})).json()["data"]
    assert [item["inwardNo"] for item in listed["items"]] == ["IN-000001"]
    none = (await staffClient.get(f"{API}/inwards", params={"supplierId": masters["other"]})).json()
    assert none["data"]["total"] == 0
    detail = (await staffClient.get(f"{API}/inwards/{inward['id']}")).json()["data"]
    assert detail["createdBy"]["id"] == inward["createdBy"]["id"]
    page = (
        await staffClient.get(f"{API}/inwards/{inward['id']}/rolls", params={"limit": 2})
    ).json()
    assert [roll["rollNo"] for roll in page["data"]["items"]] == ["S1", "S2"]
    assert (page["data"]["total"], page["data"]["pages"]) == (3, 2)
    assert (await staffClient.get(f"{API}/inwards/999/rolls")).status_code == 404


async def testReceiveADeliveryFromExcel(staffClient: AsyncClient, masters: dict[str, int]) -> None:
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.append(["Delivery from Mill A"])
    sheet.append(["Roll No.", "Film", "Micron", "Width (mm)", "Weight (kg)"])
    sheet.append(["S1", "bopp", 20, 1000.0, 500.25])
    sheet.append(["S2", "-", "-", 1000, 498])
    buffer = io.BytesIO()
    book.save(buffer)
    draft = await draftOf(staffClient, masters["mill"], buffer.getvalue(), name="slip.xlsx")
    assert (draft["rowCount"], draft["problemRows"], draft["fileName"]) == (2, 0, "slip.xlsx")
    rows = await rowsOf(staffClient, draft["id"])
    assert [(row["rowNo"], row["film"], row["widthMm"]) for row in rows] == [
        (3, "BOPP", "1000"),
        (4, "BOPP", "1000"),
    ]
    assert (await confirm(staffClient, draft["id"])).status_code == 200


async def testProblemsBlockConfirmUntilFixed(
    staffClient: AsyncClient, masters: dict[str, int]
) -> None:
    content = csvOf(
        "S1,LDPE,,20,1000,,500,,,", "S2,BOPP,,20,1000,,abc,,,", "S2,BOPP,,20,1000,,5,,,"
    )
    draft = await draftOf(staffClient, masters["mill"], content)
    assert (draft["rowCount"], draft["problemRows"], draft["totalMillWeightKg"]) == (3, 3, "505.00")
    attention = await rowsOf(staffClient, draft["id"], "attention")
    assert [messages(row) for row in attention] == [
        [("film", "Not in the film list")],
        # both copies of a repeated roll number say which row they share it with
        [("millWeightKg", "Enter a number"), ("rollNo", "Same roll number as row 4")],
        [("rollNo", "Same roll number as row 3")],
    ]
    refused = await confirm(staffClient, draft["id"])
    assert refused.status_code == 400
    assert refused.json()["message"] == "3 rows need fixing before you confirm"
    assert refused.json()["data"] == {"problemRows": 3, "warningRows": 0}

    fixed = await staffClient.patch(
        f"{API}/inwards/drafts/{draft['id']}/rows/2", json={"film": " Bopp "}
    )
    assert fixed.status_code == 200, fixed.text
    assert (fixed.json()["data"]["row"]["film"], fixed.json()["data"]["row"]["problems"]) == (
        "BOPP",
        [],
    )
    assert fixed.json()["data"]["draft"]["problemRows"] == 2
    await staffClient.patch(
        f"{API}/inwards/drafts/{draft['id']}/rows/3", json={"millWeightKg": "7"}
    )
    renamed = await staffClient.patch(
        f"{API}/inwards/drafts/{draft['id']}/rows/4", json={"rollNo": "S3"}
    )
    assert renamed.json()["data"]["draft"]["problemRows"] == 0
    assert (await confirm(staffClient, draft["id"])).status_code == 200


async def testOneRowIsCountedInTheSingular(
    staffClient: AsyncClient, db: DbProbe, masters: dict[str, int]
) -> None:
    draft = await draftOf(staffClient, masters["mill"], csvOf("S1,LDPE,,20,1000,,5,,,"))
    refused = await confirm(staffClient, draft["id"])
    assert refused.json()["message"] == "1 row needs fixing before you confirm"
    await staffClient.patch(f"{API}/inwards/drafts/{draft['id']}/rows/2", json={"film": "BOPP"})
    assert (await confirm(staffClient, draft["id"])).status_code == 200
    summary = await db.fetchval("SELECT summary FROM audit_log WHERE entity_type = 'inward'")
    assert summary == "Received IN-000001: 1 roll from Mill A"


async def testFixingARollNumberRechecksTheRowsThatShareIt(
    staffClient: AsyncClient, masters: dict[str, int]
) -> None:
    draft = await draftOf(
        staffClient, masters["mill"], csvOf("A1,BOPP,,20,1000,,5,,,", "a 1,BOPP,,20,1000,,5,,,")
    )
    assert draft["problemRows"] == 2
    path = f"{API}/inwards/drafts/{draft['id']}/rows"
    await staffClient.patch(f"{path}/3", json={"rollNo": "B1"})
    assert [messages(row) for row in await rowsOf(staffClient, draft["id"])] == [[], []]
    await staffClient.patch(f"{path}/2", json={"rollNo": "b1"})
    assert [messages(row) for row in await rowsOf(staffClient, draft["id"])] == [
        [("rollNo", "Same roll number as row 3")],
        [("rollNo", "Same roll number as row 2")],
    ]
    removed = await staffClient.delete(f"{path}/2")
    assert (removed.json()["data"]["rowCount"], removed.json()["data"]["problemRows"]) == (1, 0)
    assert (await staffClient.delete(f"{path}/2")).status_code == 404
    assert (await staffClient.patch(f"{path}/99", json={"rollNo": "X"})).status_code == 404
    assert (await staffClient.patch(f"{path}/3", json={})).status_code == 400


async def testAnEditedCellIsNoLongerShownAsCopied(
    staffClient: AsyncClient, masters: dict[str, int]
) -> None:
    draft = await draftOf(staffClient, masters["mill"], csvOf(*GOOD_ROWS))
    saved = await staffClient.patch(
        f"{API}/inwards/drafts/{draft['id']}/rows/3", json={"film": "PET", "remarks": None}
    )
    assert saved.json()["data"]["row"]["filled"] == ["micron", "supplierRollNo", "treatment"]


async def testRollsAlreadyInStockAreFlagged(
    staffClient: AsyncClient, db: DbProbe, masters: dict[str, int]
) -> None:
    first = await draftOf(staffClient, masters["mill"], csvOf("S1,BOPP,,20,1000,,5,,,"))
    assert (await confirm(staffClient, first["id"])).status_code == 200
    again = await draftOf(staffClient, masters["other"], csvOf("s 1,BOPP,,20,1000,,5,,,"))
    assert [messages(row) for row in await rowsOf(staffClient, again["id"])] == [
        [("rollNo", "Already received in IN-000001")]
    ]
    assert again["sameFile"] is None

    same = await draftOf(staffClient, masters["mill"], csvOf("S1,BOPP,,20,1000,,5,,,"))
    assert same["sameFile"]["inwardNo"] == "IN-000001"
    assert same["sameInvoice"]["inwardNo"] == "IN-000001"


async def testConfirmRechecksAgainstStockReceivedMeanwhile(
    staffClient: AsyncClient, adminClient: AsyncClient, db: DbProbe, masters: dict[str, int]
) -> None:
    mine = await draftOf(staffClient, masters["mill"], csvOf("S9,BOPP,,20,1000,,5,,,"))
    theirs = await draftOf(adminClient, masters["mill"], csvOf("S9,BOPP,,20,1000,,5,,,"))
    assert (await confirm(adminClient, theirs["id"])).status_code == 200
    refused = await confirm(staffClient, mine["id"])
    assert refused.status_code == 400
    assert await db.fetchval("SELECT count(*) FROM inwards") == 1
    assert [messages(row) for row in await rowsOf(staffClient, mine["id"])] == [
        [("rollNo", "Already received in IN-000001")]
    ]


async def testOwnNumberingGivesNewNumbersAndKeepsTheMills(
    staffClient: AsyncClient, db: DbProbe, masters: dict[str, int]
) -> None:
    await setSetting(db, "roll_number_mode", "own")
    content = csvOf("M1,BOPP,,20,1000,,5,,,", ",BOPP,,20,1000,,5,,,", header=HEADER)
    draft = await draftOf(staffClient, masters["mill"], content)
    assert (draft["rollNumberMode"], draft["problemRows"]) == ("own", 0)
    assert (await confirm(staffClient, draft["id"])).status_code == 200
    rolls = await db.fetch("SELECT roll_no, roll_no_source, mill_roll_no FROM rolls ORDER BY id")
    assert [tuple(roll.values()) for roll in rolls] == [
        ("RS 000001", "own", "M1"),
        ("RS 000002", "own", None),
    ]
    sameMill = await draftOf(staffClient, masters["mill"], csvOf("m1,BOPP,,20,1000,,5,,,"))
    otherMill = await draftOf(staffClient, masters["other"], csvOf("M1,BOPP,,20,1000,,5,,,"))
    assert sameMill["problemRows"] == 1
    assert otherMill["problemRows"] == 0
    await setSetting(db, "roll_number_mode", "mill")
    millMode = await draftOf(staffClient, masters["mill"], csvOf("M1,BOPP,,20,1000,,5,,,"))
    assert [messages(row) for row in await rowsOf(staffClient, millMode["id"])] == [
        [("rollNo", "Already received in IN-000001")]
    ]


async def testWeightWarningsNeedAccepting(
    staffClient: AsyncClient, db: DbProbe, masters: dict[str, int]
) -> None:
    draft = await draftOf(
        staffClient,
        masters["mill"],
        csvOf(
            "S1,BOPP,,20,1000,,500,,520,", "S2,LDPE,,20,1000,,500,,520,", "S3,BOPP,,20,1000,,5,,5,"
        ),
    )
    # S2 has a problem and a warning: it counts once as needing attention
    assert (draft["problemRows"], draft["warningRows"], draft["attentionRows"]) == (1, 2, 2)
    await staffClient.delete(f"{API}/inwards/drafts/{draft['id']}/rows/3")
    row = (await rowsOf(staffClient, draft["id"], "attention"))[0]
    assert messages(row, "warnings") == [
        ("scaleWeightKg", "Scale weight is 4% above the mill weight")
    ]
    refused = await confirm(staffClient, draft["id"])
    assert refused.json()["message"] == "1 row has a weight warning. Accept it to confirm"
    accepted = await confirm(staffClient, draft["id"], acceptWarnings=True)
    assert accepted.status_code == 200, accepted.text
    weighed = await db.fetch(
        "SELECT r.scale_weight_kg, r.scale_weighed_stage, "
        "r.scale_weighed_by = i.created_by AS mine, r.scale_weighed_at IS NOT NULL AS dated "
        "FROM rolls r JOIN inwards i ON i.id = r.inward_id"
    )
    assert tuple(weighed[0].values()) == (520, "receipt", True, True)


async def testWeighingOnArrivalNeedsEveryScaleWeight(
    staffClient: AsyncClient, db: DbProbe, masters: dict[str, int]
) -> None:
    await setSetting(db, "weigh_on_receipt", True)
    draft = await draftOf(staffClient, masters["mill"], csvOf(*GOOD_ROWS))
    assert (draft["weighOnReceipt"], draft["problemRows"], draft["unweighedRows"]) == (True, 3, 3)
    for rowNo, kg in ((2, "500"), (3, "510"), (4, "300.4")):
        await staffClient.patch(
            f"{API}/inwards/drafts/{draft['id']}/rows/{rowNo}", json={"scaleWeightKg": kg}
        )
    assert (await confirm(staffClient, draft["id"])).status_code == 200


async def testChangingTheDetailsRechecksEveryRow(
    staffClient: AsyncClient, masters: dict[str, int]
) -> None:
    draft = await draftOf(staffClient, masters["mill"], csvOf("S1,BOPP,,20,1000,,500,10,515,"))
    assert draft["warningRows"] == 0
    path = f"{API}/inwards/drafts/{draft['id']}"
    changed = await staffClient.patch(
        path, json={"millWeightBasis": "gross", "supplierInvoiceNo": " X9 "}
    )
    assert changed.status_code == 200, changed.text
    assert (changed.json()["data"]["warningRows"], changed.json()["data"]["supplierInvoiceNo"]) == (
        1,
        "X9",
    )
    future = await staffClient.patch(path, json={"receivedOn": str(TODAY + timedelta(days=1))})
    assert future.status_code == 400
    assert future.json()["data"]["errors"] == [
        {"field": "receivedOn", "reason": "Can't be in the future"}
    ]
    closed = await staffClient.patch(path, json={"supplierId": masters["closed"]})
    assert closed.json()["message"] == "This supplier is no longer active"
    assert (await staffClient.patch(path, json={"supplierId": None})).status_code == 400


@pytest.mark.parametrize(
    ("changes", "status", "message"),
    [
        ({"receivedOn": str(TODAY + timedelta(days=1))}, 400, "Can't be in the future"),
        ({"supplierInvoiceDate": str(TODAY + timedelta(days=3))}, 400, "Can't be in the future"),
        ({"supplierId": "999"}, 404, "Supplier not found"),
        ({"millWeightBasis": "tare"}, 400, None),
        ({"supplierInvoiceNo": "   "}, 400, None),
    ],
)
async def testBadDetailsAreRefused(
    staffClient: AsyncClient,
    db: DbProbe,
    masters: dict[str, int],
    changes: dict[str, str],
    status: int,
    message: str | None,
) -> None:
    response = await upload(staffClient, masters["mill"], csvOf(*GOOD_ROWS), **changes)
    assert response.status_code == status, response.text
    if message:
        assert response.json()["message"] == message
    assert await db.fetchval("SELECT count(*) FROM inward_drafts") == 0


async def testAnInactiveSupplierIsRefused(
    staffClient: AsyncClient, masters: dict[str, int]
) -> None:
    response = await upload(staffClient, masters["closed"], csvOf(*GOOD_ROWS))
    assert response.json()["message"] == "This supplier is no longer active"


@pytest.mark.parametrize(
    ("name", "content", "message"),
    [
        ("slip.pdf", b"%PDF", "Upload a .xlsx or .csv file"),
        ("slip.csv", b"", "This file is empty"),
        (
            "slip.xlsx",
            b"Roll No\nS1\n",
            "This file isn't really a .xlsx file. Open it and save it again",
        ),
        ("slip.xlsx", b"PK\x03\x04junk", "This file can't be read as an Excel workbook (.xlsx)"),
        (
            "slip.csv",
            b"Roll No,Film\nS1,BOPP\n",
            "No column found for: Micron, Width (mm), Weight (kg). Check the header row",
        ),
        (
            "slip.csv",
            b"Roll No,Roll,Film,Mic,Width,Wt\n",
            "Two columns mean Roll no.. Keep one of them",
        ),
        ("slip.csv", csvOf(), "No rolls found below the header row"),
    ],
)
async def testFilesThatCanNotBeReadAreRefusedAndLeaveNothing(
    staffClient: AsyncClient,
    db: DbProbe,
    masters: dict[str, int],
    settings: Settings,
    name: str,
    content: bytes,
    message: str,
) -> None:
    response = await upload(staffClient, masters["mill"], content, name=name)
    assert response.status_code == 400, response.text
    assert response.json()["message"] == message
    # every file problem is reported against the file, so it shows under it
    assert response.json()["data"] == {"errors": [{"field": "file", "reason": message}]}
    assert await db.fetchval("SELECT count(*) FROM inward_drafts") == 0
    assert storedFiles(settings) == []


async def testDraftsBelongToWhoeverUploadedThem(
    staffClient: AsyncClient, adminClient: AsyncClient, masters: dict[str, int]
) -> None:
    draft = await draftOf(staffClient, masters["mill"], csvOf(*GOOD_ROWS))
    path = f"{API}/inwards/drafts/{draft['id']}"
    assert (await adminClient.get(path)).status_code == 404
    assert (await adminClient.get(f"{path}/rows")).status_code == 404
    assert (await adminClient.delete(path)).status_code == 404
    assert (await confirm(adminClient, draft["id"])).status_code == 404
    assert (await adminClient.get(f"{API}/inwards/drafts")).json()["data"]["total"] == 0
    mine = (await staffClient.get(f"{API}/inwards/drafts")).json()["data"]
    assert [item["id"] for item in mine["items"]] == [draft["id"]]


async def testARequestIdUsedBySomeoneElseIsAConflict(
    staffClient: AsyncClient, adminClient: AsyncClient, masters: dict[str, int]
) -> None:
    clientRequestId = str(uuid.uuid4())
    theirs = await draftOf(adminClient, masters["mill"], csvOf("S1,BOPP,,20,1000,,5,,,"))
    assert (
        await confirm(adminClient, theirs["id"], clientRequestId=clientRequestId)
    ).status_code == 200
    mine = await draftOf(staffClient, masters["mill"], csvOf("S2,BOPP,,20,1000,,5,,,"))
    clash = await confirm(staffClient, mine["id"], clientRequestId=clientRequestId)
    assert clash.status_code == 409


async def testOpenDraftsAreLimited(
    staffClient: AsyncClient, db: DbProbe, masters: dict[str, int], staff: Any
) -> None:
    for number in range(10):
        await db.execute(
            "INSERT INTO inward_drafts (status, supplier_id, supplier_invoice_no, "
            "supplier_invoice_date, received_on, mill_weight_basis, source_file_key, "
            "source_file_name, source_file_bytes, source_file_sha256, created_by) "
            "VALUES ('ready', $1, 'I', $2, $2, 'net', $3, 'a.csv', 1, $4, $5)",
            masters["mill"],
            TODAY,
            f"k{number}",
            "0" * 64,
            staff.id,
        )
    response = await upload(staffClient, masters["mill"], csvOf(*GOOD_ROWS))
    assert response.status_code == 409
    assert (
        response.json()["message"]
        == "You have 10 unfinished deliveries. Confirm or discard one first"
    )


async def testDiscardingRemovesTheDraftAndItsFile(
    staffClient: AsyncClient, db: DbProbe, masters: dict[str, int], settings: Settings
) -> None:
    draft = await draftOf(staffClient, masters["mill"], csvOf(*GOOD_ROWS))
    key = await db.fetchval("SELECT source_file_key FROM inward_drafts")
    assert storedBytes(settings, key) is not None
    assert (await staffClient.delete(f"{API}/inwards/drafts/{draft['id']}")).status_code == 200
    assert storedBytes(settings, key) is None
    assert await db.fetchval("SELECT count(*) FROM inward_draft_rows") == 0
    assert (await staffClient.delete(f"{API}/inwards/drafts/{draft['id']}")).status_code == 404


async def testAnEmptyDraftCanNotBeConfirmed(
    staffClient: AsyncClient, masters: dict[str, int]
) -> None:
    draft = await draftOf(staffClient, masters["mill"], csvOf("S1,BOPP,,20,1000,,5,,,"))
    await staffClient.delete(f"{API}/inwards/drafts/{draft['id']}/rows/2")
    refused = await confirm(staffClient, draft["id"])
    assert refused.json()["message"] == "There are no rolls to receive"


async def testConfirmingAMissingDraftIsNotFound(staffClient: AsyncClient) -> None:
    assert (await confirm(staffClient, 12345)).status_code == 404
