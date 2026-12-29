# The price list through the API: admins add, change and retire prices (with
# step-up), overlapping prices for the same customer and spec are refused,
# staff read prices but can't change them, and viewers never see them.

from datetime import date, timedelta
from typing import Any

from httpx import AsyncClient, Response

from tests.api.test_route_rolls import fieldErrors

PRICES = "/api/v1/prices"


def day(offset: int) -> str:
    return (date.today() + timedelta(days=offset)).isoformat()


async def addPrice(client: AsyncClient, **body: Any) -> Response:
    payload = {"film": "BOPP", "micron": "20", "ratePerKg": "182.50", "validFrom": day(0)} | body
    return await client.post(PRICES, json=payload)


async def madePrice(client: AsyncClient, **body: Any) -> dict[str, Any]:
    response = await addPrice(client, **body)
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


async def testAnAdminAddsGeneralAndCustomerPrices(
    adminClient: AsyncClient,
    staffClient: AsyncClient,
    customers: dict[str, int],
    masters: dict[str, int],
) -> None:
    general = await madePrice(adminClient)
    assert (general["customer"], general["ratePerKg"], general["past"]) == (None, "182.50", False)
    own = await madePrice(adminClient, customerId=customers["prime"], ratePerKg="179.00")
    assert own["customer"]["name"] == "Prime Flexipack"
    listed = (await staffClient.get(PRICES)).json()["data"]
    assert listed["counts"] == {"all": 2, "general": 1, "customer": 1}
    assert [item["id"] for item in listed["items"]] == [own["id"], general["id"]]
    assert listed["canManage"] is False
    options = (await staffClient.get(f"{PRICES}/filter-options")).json()["data"]
    assert options["films"] == ["BOPP"]


async def testOverlappingPricesForTheSameSpecAreRefused(
    adminClient: AsyncClient, masters: dict[str, int]
) -> None:
    await madePrice(adminClient, validTo=day(10))
    clash = await addPrice(adminClient, validFrom=day(5))
    start = f"{date.today():%d %b %Y}"
    assert f"from {start} for the same customer" in fieldErrors(clash)["validFrom"]
    later = await addPrice(adminClient, validFrom=day(11), ratePerKg="190.00")
    assert later.status_code == 200, later.text
    assert later.json()["data"]["upcoming"] is True
    backwards = await addPrice(adminClient, film="PET", validFrom=day(5), validTo=day(1))
    assert backwards.status_code == 400
    fine = await addPrice(adminClient, film="PET", micron="12.25")
    assert fieldErrors(fine) == {"body.micron": "Use at most 1 decimal place"}


async def testTheAuditLogNamesAPriceBySpecAndRate(
    adminClient: AsyncClient, masters: dict[str, int]
) -> None:
    await madePrice(adminClient, treatment="Corona", widthMm="1000.0")
    await madePrice(adminClient, film=None, micron=None, ratePerKg="150.00")
    entries = (await adminClient.get("/api/v1/audit?entityType=price")).json()["data"]["items"]
    assert [entry["entityLabel"] for entry in entries] == [
        "Any film · ₹150.00/kg",
        "BOPP · Corona · 20 mic · 1,000 mm · ₹182.50/kg",
    ]
    unknown = await addPrice(adminClient, film="Nylon")
    assert "film" in fieldErrors(unknown)


async def testAnAdminChangesAndRetiresAPrice(
    adminClient: AsyncClient, masters: dict[str, int]
) -> None:
    price = await madePrice(adminClient)
    changed = await adminClient.patch(
        f"{PRICES}/{price['id']}", json={"version": price["version"], "ratePerKg": "185.00"}
    )
    assert changed.status_code == 200, changed.text
    assert (changed.json()["data"]["ratePerKg"], changed.json()["data"]["version"]) == (
        "185.00",
        2,
    )
    stale = await adminClient.patch(
        f"{PRICES}/{price['id']}", json={"version": 1, "ratePerKg": "186.00"}
    )
    assert stale.status_code == 409
    retired = await adminClient.post(
        f"{PRICES}/{price['id']}/retire", json={"version": 2, "reason": "Mill raised prices"}
    )
    assert retired.status_code == 200, retired.text
    assert (await adminClient.get(PRICES)).json()["data"]["counts"]["all"] == 0


async def testStaffCannotChangePricesAndViewersCannotSeeThem(
    staffClient: AsyncClient, viewerClient: AsyncClient, masters: dict[str, int]
) -> None:
    assert (await addPrice(staffClient)).status_code == 403
    assert (await viewerClient.get(PRICES)).status_code == 403
