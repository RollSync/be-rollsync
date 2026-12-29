# Packing through the API: the rolls of a hold (or picked rolls) with what the
# scale should read, saving scale weights at the version read (a stale screen
# is refused and nothing is saved), the weights showing on roll details, and
# the packing sheet.

from datetime import datetime

import pytest
from httpx import AsyncClient

from tests.api.test_route_rolls import ROWS, receive, roll, rollIds
from tests.support.accounts import DbProbe
from tests.support.holds import madeHold
from tests.support.sheets import sheetFacts

PACKING = "/api/v1/packing"


@pytest.fixture
async def stock(staffClient: AsyncClient, masters: dict[str, int], db: DbProbe) -> dict[str, int]:
    await receive(staffClient, masters["mill"], *ROWS)
    return await rollIds(db)


async def testAHoldsRollsAreWeighedAndSaved(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int]
) -> None:
    held = await madeHold(staffClient, customers["prime"], [stock["S 1"], stock["S 2"]])
    packing = (await staffClient.get(PACKING, params={"holdId": held["id"]})).json()["data"]
    assert packing["hold"]["holdNo"] == held["holdNo"]
    assert [row["rollNo"] for row in packing["rows"]] == ["S 1", "S 2"]
    assert (packing["weighedCount"], packing["canSave"]) == (0, True)
    first = packing["rows"][0]
    saved = await staffClient.post(
        f"{PACKING}/weights",
        json={
            "holdId": held["id"],
            "weights": [
                {"rollId": first["rollId"], "version": first["version"], "scaleWeightKg": "501.20"}
            ],
        },
    )
    assert saved.status_code == 200, saved.text
    after = saved.json()["data"]
    assert after["weighedCount"] == 1
    assert after["rows"][0]["scaleWeightKg"] == "501.20"
    detail = await roll(staffClient, stock["S 1"])
    assert detail["scaleWeightKg"] == "501.20"
    assert detail["history"][0]["kind"] == "edit"


async def testAStaleScreenSavesNothing(
    staffClient: AsyncClient, stock: dict[str, int], db: DbProbe
) -> None:
    picked = await staffClient.get(PACKING, params={"rollId": [stock["S 1"], stock["S 3"]]})
    rows = picked.json()["data"]["rows"]
    stale = await staffClient.post(
        f"{PACKING}/weights",
        json={
            "weights": [
                {
                    "rollId": rows[0]["rollId"],
                    "version": rows[0]["version"],
                    "scaleWeightKg": "500",
                },
                {"rollId": rows[1]["rollId"], "version": 99, "scaleWeightKg": "300"},
            ]
        },
    )
    assert stale.status_code == 409
    assert stale.json()["message"] == "Someone else changed 1 of these rolls"
    assert await db.fetchval("SELECT count(*) FROM rolls WHERE scale_weight_kg IS NOT NULL") == 0


async def testThePackingSheetDownloadsAndViewersCannotWeigh(
    staffClient: AsyncClient, viewerClient: AsyncClient, stock: dict[str, int]
) -> None:
    sheet = await staffClient.get(f"{PACKING}/sheet.xlsx", params={"rollId": [stock["S 1"]]})
    assert sheet.status_code == 200
    assert isinstance(sheetFacts(sheet.content)["Date"], datetime)
    refused = await viewerClient.post(
        f"{PACKING}/weights",
        json={"weights": [{"rollId": stock["S 1"], "version": 1, "scaleWeightKg": "500"}]},
    )
    assert refused.status_code == 403
