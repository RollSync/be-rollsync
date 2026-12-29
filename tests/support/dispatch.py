# Helpers for the dispatch tests: checking, making, reading and changing
# dispatches through the API.

import uuid
from datetime import date
from typing import Any

from httpx import AsyncClient, Response

DISPATCHES = "/api/v1/dispatches"


# A dispatch to the customer of these rolls (each at the weight given, or
# 100 kg); body adds or overrides fields.
async def createDispatch(
    client: AsyncClient, customer: int, rollIds: list[int], **body: Any
) -> Response:
    payload = {
        "clientRequestId": str(uuid.uuid4()),
        "customerId": customer,
        "invoiceNo": f"INV/{uuid.uuid4().hex[:6]}",
        "invoiceDate": date.today().isoformat(),
        "transporter": "Shree Logistics",
        "vehicleNo": "MH12 AB 1234",
        "lrNo": "LR-889",
        "items": [{"rollId": rollId, "weightKg": "100.00"} for rollId in rollIds],
    } | body
    return await client.post(DISPATCHES, json=payload)


async def madeDispatch(client: AsyncClient, customer: int, rollIds: list[int]) -> dict[str, Any]:
    response = await createDispatch(client, customer, rollIds)
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


async def dispatch(client: AsyncClient, dispatchId: int) -> dict[str, Any]:
    response = await client.get(f"{DISPATCHES}/{dispatchId}")
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


async def check(client: AsyncClient, customer: int, rollIds: list[int]) -> Response:
    return await client.post(
        f"{DISPATCHES}/check", json={"customerId": customer, "rollIds": rollIds}
    )
