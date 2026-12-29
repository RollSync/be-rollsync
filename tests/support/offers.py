# Helpers for the offer tests: drafting, reading and changing offers through
# the API, and filling in the letterhead offers need before they are issued.

import uuid
from datetime import date, timedelta
from typing import Any

from httpx import AsyncClient, Response

from tests.api.test_route_inwards import setSetting
from tests.support.accounts import DbProbe

OFFERS = "/api/v1/offers"


def inDays(days: int) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


async def fillLetterhead(db: DbProbe) -> None:
    await setSetting(db, "company_name", "Acme Films Pvt Ltd")
    await setSetting(db, "company_gstin", "27ABCDE1234F1Z5")
    await setSetting(db, "company_email", "sales@acme.example")


# A draft for the customer; lines are (rollId, rate) pairs.
async def createOffer(
    client: AsyncClient, customer: int, lines: list[tuple[int, str]], **body: Any
) -> Response:
    payload = {
        "clientRequestId": str(uuid.uuid4()),
        "customerId": customer,
        "validUntil": inDays(7),
        "terms": "Prices per kg, before GST.",
        "lines": [{"rollId": rollId, "ratePerKg": rate} for rollId, rate in lines],
    } | body
    return await client.post(OFFERS, json=payload)


async def madeOffer(
    client: AsyncClient, customer: int, lines: list[tuple[int, str]]
) -> dict[str, Any]:
    response = await createOffer(client, customer, lines)
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


async def offer(client: AsyncClient, offerId: int) -> dict[str, Any]:
    response = await client.get(f"{OFFERS}/{offerId}")
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


# POST /offers/{id}/<action> at the offer's current version.
async def act(client: AsyncClient, offerId: int, action: str, **body: Any) -> Response:
    body.setdefault("version", (await offer(client, offerId))["version"])
    return await client.post(f"{OFFERS}/{offerId}/{action}", json=body)


async def issuedOffer(
    client: AsyncClient, customer: int, lines: list[tuple[int, str]]
) -> dict[str, Any]:
    made = await madeOffer(client, customer, lines)
    response = await act(client, made["id"], "issue")
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data
