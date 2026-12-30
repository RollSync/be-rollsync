# The packing-list check through the API: a list per roll (matched, weight
# off, missing, extra) and per spec, deciding the differences (reject writes
# the roll off), the claim sheet, a new upload replacing the old, a file with
# problems refused, the inward's supplier locked once checked, the email to
# admins, and who may do what.

from decimal import Decimal
from typing import Any

import pypdfium2
import pytest
from httpx import AsyncClient, Response

from tests.api.test_route_inwards import confirm, csvOf, draftOf, setSetting
from tests.api.test_route_rolls import HEADER, ROWS, fieldErrors, receive, roll, rollIds
from tests.support.accounts import DbProbe
from tests.support.offers import fillLetterhead

INWARDS = "/api/v1/inwards"
ROLL_HEADER = "Roll No,Film,Treatment,Mic,Width,Net Wt"
SPEC_HEADER = "Film,Treatment,Mic,Width,Net Wt,Rolls"
PDF_MEDIA_TYPE = "application/pdf"


@pytest.fixture
async def inward(staffClient: AsyncClient, masters: dict[str, int]) -> dict[str, Any]:
    return await receive(staffClient, masters["mill"], *ROWS)


async def upload(client: AsyncClient, inwardId: int, content: bytes, **fields: str) -> Response:
    return await client.post(
        f"{INWARDS}/{inwardId}/packing-list",
        files={"file": ("list.csv", content, "text/csv")},
        data=fields,
    )


async def uploaded(
    client: AsyncClient, inwardId: int, content: bytes, **fields: str
) -> dict[str, Any]:
    response = await upload(client, inwardId, content, **fields)
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


async def decide(client: AsyncClient, inwardId: int, *decisions: dict[str, Any]) -> Response:
    body = {"decisions": list(decisions)}
    return await client.put(f"{INWARDS}/{inwardId}/reconciliation/decisions", json=body)


# result -> the supplier roll number (or roll number) of each difference.
def differencesOf(check: dict[str, Any]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for line in check["differences"]:
        found.setdefault(line["result"], []).append(line["supplierRollNo"] or line["rollNo"])
    return found


def lineFor(check: dict[str, Any], result: str) -> dict[str, Any]:
    lines: list[dict[str, Any]] = check["differences"]
    return next(line for line in lines if line["result"] == result)


async def testAListPerRollFindsEveryKindOfDifference(
    staffClient: AsyncClient,
    adminClient: AsyncClient,
    inward: dict[str, Any],
    db: DbProbe,
) -> None:
    inwardId = inward["id"]
    await fillLetterhead(db)
    empty = (await staffClient.get(f"{INWARDS}/{inwardId}/reconciliation")).json()["data"]
    assert (empty["packingList"], empty["status"], empty["actions"]["upload"]) == (None, None, True)
    content = csvOf(
        "S1,BOPP,Corona,20,1000,500",
        "S-2,BOPP,,20,1200,530",
        "S 9,PET,,12,800,300",
        header=ROLL_HEADER,
    )
    check = await uploaded(staffClient, inwardId, content, supplierListNo="PL-7")
    assert check["packingList"]["mode"] == "per_roll"
    assert check["packingList"]["supplierListNo"] == "PL-7"
    assert check["status"] == "open"
    assert differencesOf(check) == {
        "missing": ["S 9"],
        "weight_mismatch": ["S-2"],
        "extra": ["S 3"],
    }
    assert [line["rollNo"] for line in check["matched"]] == ["S 1"]
    weight = lineFor(check, "weight_mismatch")
    assert [Decimal(weight[key]) for key in ("listedKg", "receivedKg", "tolerancePct")] == [
        Decimal(530),
        Decimal("510.5"),
        Decimal("0.5"),
    ]
    assert weight["decisions"] == ["accept", "claim", "reject"]
    assert lineFor(check, "missing")["decisions"] == ["accept", "claim"]
    assert lineFor(check, "extra")["decisions"] == ["accept", "reject"]
    assert check["actions"] == {"upload": True, "decide": False, "claimSheet": False}
    detail = (await staffClient.get(f"{INWARDS}/{inwardId}")).json()["data"]
    assert (detail["reconStatus"], detail["actions"]["reconcile"]) == ("open", True)
    mails = await db.fetch(
        "SELECT kind, to_address FROM notification_outbox WHERE kind = $1", "recon_waiting"
    )
    assert [row["to_address"] for row in mails] == ["admin@example.com"]

    refused = await decide(staffClient, inwardId, {"lineId": weight["id"], "decision": "claim"})
    assert refused.status_code == 403
    decided = await decide(
        adminClient,
        inwardId,
        {"lineId": weight["id"], "decision": "claim", "note": "19.5 kg short"},
        {"lineId": lineFor(check, "missing")["id"], "decision": "claim"},
        {"lineId": lineFor(check, "extra")["id"], "decision": "reject"},
    )
    assert decided.status_code == 200, decided.text
    after = decided.json()["data"]
    assert after["status"] == "decided"
    assert after["claim"]["missingRolls"] == 1
    assert after["actions"]["claimSheet"] is True
    rejected = lineFor(after, "extra")
    assert (rejected["decision"], rejected["decisions"]) == ("reject", [])
    ids = await rollIds(db)
    assert (await roll(adminClient, ids["S 3"]))["status"] == "written_off"
    detail = (await staffClient.get(f"{INWARDS}/{inwardId}")).json()["data"]
    assert detail["reconStatus"] == "clear"
    locked = await decide(adminClient, inwardId, {"lineId": rejected["id"], "decision": "accept"})
    assert locked.status_code == 400
    assert "written off" in fieldErrors(locked)["decisions"]
    sheet = await staffClient.get(f"{INWARDS}/{inwardId}/reconciliation/claim.pdf")
    assert sheet.status_code == 200
    assert sheet.headers["content-type"].startswith(PDF_MEDIA_TYPE)
    original = await staffClient.get(f"{INWARDS}/{inwardId}/packing-list/file")
    assert original.status_code == 200
    assert original.content == content


# The text of the inward's claim sheet, read back from its first page.
async def claimText(client: AsyncClient, inwardId: int) -> str:
    sheet = await client.get(f"{INWARDS}/{inwardId}/reconciliation/claim.pdf")
    assert sheet.status_code == 200, sheet.text
    document = pypdfium2.PdfDocument(sheet.content)
    try:
        text: str = document[0].get_textpage().get_text_range()
        return text
    finally:
        document.close()


async def testTheClaimSheetNeedsTheLetterhead(
    staffClient: AsyncClient, adminClient: AsyncClient, inward: dict[str, Any], db: DbProbe
) -> None:
    check = await uploaded(
        staffClient, inward["id"], csvOf("S 9,PET,,12,800,300", header=ROLL_HEADER)
    )
    claim = {"lineId": lineFor(check, "missing")["id"], "decision": "claim"}
    assert (await decide(adminClient, inward["id"], claim)).status_code == 200
    message = (
        "Fill in company name and GSTIN in Settings → Offer letterhead before making a claim sheet"
    )
    refused = await staffClient.get(f"{INWARDS}/{inward['id']}/reconciliation/claim.pdf")
    assert (refused.status_code, refused.json()["message"]) == (400, message)

    await fillLetterhead(db)
    await setSetting(db, "company_phone", "020 1234")
    text = await claimText(staffClient, inward["id"])
    assert "020 1234" in text
    assert "GSTIN " in text
    assert "For " in text


async def testAListWithoutRollNumbersIsComparedPerSpec(
    staffClient: AsyncClient, inward: dict[str, Any]
) -> None:
    content = csvOf(
        "BOPP,Corona,20,1000,500,1",
        "BOPP,,20,1200,510.5,2",
        "PET,,12,800,300,1",
        header=SPEC_HEADER,
    )
    check = await uploaded(staffClient, inward["id"], content)
    assert check["packingList"]["mode"] == "per_spec"
    assert [line["level"] for line in check["differences"]] == ["spec"]
    short = check["differences"][0]
    assert (short["result"], short["listedRolls"], short["receivedRolls"]) == ("missing", 2, 1)
    assert "reject" not in short["decisions"]
    assert len(check["matched"]) == 2


async def testANewListReplacesTheOldOneAndItsDecisions(
    staffClient: AsyncClient, adminClient: AsyncClient, inward: dict[str, Any], db: DbProbe
) -> None:
    first = await uploaded(
        staffClient, inward["id"], csvOf("S 9,PET,,12,800,300", header=ROLL_HEADER)
    )
    line = lineFor(first, "missing")
    await decide(adminClient, inward["id"], {"lineId": line["id"], "decision": "accept"})
    content = csvOf(*(row.rsplit(",", 1)[0] for row in ROWS), header=ROLL_HEADER)
    second = await uploaded(staffClient, inward["id"], content)
    assert (second["status"], second["differences"]) == ("decided", [])
    assert len(second["matched"]) == 3
    lists = await db.fetch("SELECT status FROM packing_lists ORDER BY id")
    assert [row["status"] for row in lists] == ["cancelled", "confirmed"]
    stale = await decide(adminClient, inward["id"], {"lineId": line["id"], "decision": "claim"})
    assert stale.status_code == 404


async def testAFileWithProblemsIsRefusedWithTheRowsToFix(
    staffClient: AsyncClient, inward: dict[str, Any], db: DbProbe
) -> None:
    content = csvOf(
        "S 1,BOPP,Corona,20,1000,abc",
        "S 2,BOPP,,20,1200,510",
        "S-2,BOPP,,20,1200,510",
        header=ROLL_HEADER,
    )
    response = await upload(staffClient, inward["id"], content)
    assert response.status_code == 400
    message = fieldErrors(response)["file"]
    assert message.startswith("Row 2, ")
    assert "Row 4, Roll no.: " in message
    assert await db.fetchval("SELECT count(*) FROM packing_lists") == 0
    empty = await upload(staffClient, inward["id"], csvOf(header=ROLL_HEADER))
    assert empty.status_code == 400


async def testTheSupplierIsLockedOnceTheListIsChecked(
    staffClient: AsyncClient, masters: dict[str, int], inward: dict[str, Any]
) -> None:
    await uploaded(
        staffClient, inward["id"], csvOf("S 1,BOPP,Corona,20,1000,500", header=ROLL_HEADER)
    )
    detail = (await staffClient.get(f"{INWARDS}/{inward['id']}")).json()["data"]
    body = {"version": detail["version"], "supplierId": masters["other"]}
    response = await staffClient.patch(f"{INWARDS}/{inward['id']}", json=body)
    assert response.status_code == 400
    assert "packing list" in fieldErrors(response)["supplierId"]


async def testViewersCantSeeTheCheck(viewerClient: AsyncClient, inward: dict[str, Any]) -> None:
    response = await viewerClient.get(f"{INWARDS}/{inward['id']}/reconciliation")
    assert response.status_code == 403


async def testTheBatchNumberNeverStandsInForTheRollNumber(
    staffClient: AsyncClient, masters: dict[str, int]
) -> None:
    delivery = csvOf(
        "M-1,BOPP,Corona,20,1000,500,A-01,B-7",
        "M-2,BOPP,,20,1000,500,,-",
        header=f"{HEADER},Batch No",
    )
    draft = await draftOf(staffClient, masters["other"], delivery)
    batched = (await confirm(staffClient, draft["id"])).json()["data"]
    content = csvOf("m 1,BOPP,Corona,20,1000,500", "M2,BOPP,,20,1000,500", header=ROLL_HEADER)
    check = await uploaded(staffClient, batched["id"], content, supplierListNo="PL-B")
    assert (check["status"], check["totals"]["matched"]) == ("decided", 2)
