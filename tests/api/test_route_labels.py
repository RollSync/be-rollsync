# Labels through the API: the sizes come from Settings (a bad size is
# refused there), and the PDF has one page per label, in the order asked, at
# the chosen size, for staff and admins only.

import re
import zlib
from typing import Any

import pytest
from httpx import AsyncClient

from app.constants.const_settings import SETTING_LABEL_SIZES
from tests.api.test_route_inwards import setSetting
from tests.api.test_route_rolls import ROWS, edit, fieldErrors, receive, roll, rollIds
from tests.support.accounts import DbProbe

LABELS = "/api/v1/labels"
# A PDF page object and its MediaBox ("[0 0 283.46 141.73]" for 100 x 50 mm).
PAGE = re.compile(rb"/Type\s*/Page\b")
MEDIA_BOX = re.compile(rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)\s*\]")
POINTS_PER_MM = 72 / 25.4
STREAM = re.compile(rb"stream\r?\n(.*?)\r?\nendstream", re.S)


@pytest.fixture
async def stock(staffClient: AsyncClient, masters: dict[str, int], db: DbProbe) -> dict[str, int]:
    await receive(staffClient, masters["mill"], *ROWS)
    return await rollIds(db)


async def printPdf(client: AsyncClient, **body: Any) -> bytes:
    response = await client.post(f"{LABELS}/pdf", json=body)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert "rollsync-labels-" in response.headers["content-disposition"]
    return response.content


# The PDF with its compressed streams inflated (WeasyPrint packs the page
# objects into compressed object streams).
def inflated(content: bytes) -> bytes:
    parts = [content]
    for stream in STREAM.findall(content):
        try:
            parts.append(zlib.decompress(stream))
        except zlib.error:
            continue
    return b"\n".join(parts)


def pageSizesMm(content: bytes) -> list[tuple[int, int]]:
    return [
        (round(float(width) / POINTS_PER_MM), round(float(height) / POINTS_PER_MM))
        for width, height in MEDIA_BOX.findall(inflated(content))
    ]


async def testTheRulesListTheSizesInSettings(staffClient: AsyncClient, db: DbProbe) -> None:
    await setSetting(db, SETTING_LABEL_SIZES, ["75x50", "100x75"])
    rules = (await staffClient.get(f"{LABELS}/rules")).json()["data"]
    assert rules["sizes"] == [
        {"key": "75x50", "widthMm": 75, "heightMm": 50},
        {"key": "100x75", "widthMm": 100, "heightMm": 75},
    ]
    limits = (rules["defaultSize"], rules["maxRolls"], rules["maxCopies"], rules["maxLabels"])
    assert limits == ("75x50", 200, 10, 400)


async def testThePdfHasOnePagePerLabelAtTheChosenSize(
    staffClient: AsyncClient, stock: dict[str, int]
) -> None:
    content = await printPdf(staffClient, rollIds=[stock["S 2"], stock["S 1"]], copies=2)
    assert content.startswith(b"%PDF")
    assert len(PAGE.findall(inflated(content))) == 4
    assert set(pageSizesMm(content)) == {(100, 50)}
    larger = await printPdf(staffClient, rollIds=[stock["S 3"]], size="100x75")
    assert pageSizesMm(larger) == [(100, 75)]


async def testBadRequestsAreRefused(
    staffClient: AsyncClient, viewerClient: AsyncClient, stock: dict[str, int]
) -> None:
    unknown = await staffClient.post(
        f"{LABELS}/pdf", json={"rollIds": [stock["S 1"]], "size": "9x9"}
    )
    assert fieldErrors(unknown) == {"size": "Choose one of the label sizes in Settings"}
    missing = await staffClient.post(f"{LABELS}/pdf", json={"rollIds": [stock["S 1"], 999999]})
    assert fieldErrors(missing) == {"rollIds": "1 of these rolls doesn't exist"}
    tooMany = await staffClient.post(
        f"{LABELS}/pdf", json={"rollIds": [stock["S 1"]], "copies": 11}
    )
    assert tooMany.status_code == 400
    ids = list(range(1, 42))
    overLimit = await staffClient.post(f"{LABELS}/pdf", json={"rollIds": ids, "copies": 10})
    assert fieldErrors(overLimit) == {
        "copies": "At most 400 labels fit in one PDF; this asks for 410"
    }
    assert (await viewerClient.post(f"{LABELS}/pdf", json={"rollIds": [1]})).status_code == 403
    assert (await viewerClient.get(f"{LABELS}/rules")).status_code == 403


async def testSettingsRefuseABadLabelSize(adminClient: AsyncClient) -> None:
    response = await adminClient.patch(
        "/api/v1/settings", json={"values": {"label_sizes": ["100x50", "big"]}}
    )
    assert fieldErrors(response) == {
        "label_sizes": '"big" isn\'t right. Each size must look like 100x50 '
        "(width x height in mm, 20 to 200)"
    }


async def testAPrintedLabelLocksTheRollNoForStaffAndARenumberMarksItOutOfDate(
    staffClient: AsyncClient, adminClient: AsyncClient, stock: dict[str, int]
) -> None:
    rollId = stock["S 1"]
    before = await roll(staffClient, rollId)
    assert before["label"] is None
    assert "rollNo" in [field["key"] for field in before["actions"]["edit"]["fields"]]

    await printPdf(staffClient, rollIds=[rollId])
    printed = await roll(staffClient, rollId)
    assert (printed["label"]["rollNo"], printed["label"]["outdated"]) == ("S 1", False)
    # Printing isn't an edit: the version stays.
    assert printed["version"] == before["version"]
    staffEdit = printed["actions"]["edit"]
    assert "rollNo" not in [field["key"] for field in staffEdit["fields"]]
    assert "only an admin" in staffEdit["note"]
    refused = await edit(staffClient, rollId, rollNo="S 1A")
    assert refused.status_code == 400, refused.text
    assert "only an admin" in fieldErrors(refused)["rollNo"]
    # Other fields stay editable.
    assert (await edit(staffClient, rollId, locationCode="B-09")).status_code == 200

    assert (await edit(adminClient, rollId, rollNo="S 1A")).status_code == 200
    renumbered = await roll(staffClient, rollId)
    assert (renumbered["label"]["rollNo"], renumbered["label"]["outdated"]) == ("S 1", True)
    # The label is out of date, so the number no longer locks until it is printed again.
    assert "rollNo" in [field["key"] for field in renumbered["actions"]["edit"]["fields"]]
    await printPdf(staffClient, rollIds=[rollId])
    reprinted = await roll(staffClient, rollId)
    assert (reprinted["label"]["rollNo"], reprinted["label"]["outdated"]) == ("S 1A", False)
