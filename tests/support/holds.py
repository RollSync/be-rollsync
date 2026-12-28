# Helpers for the hold tests: making, reading and changing holds through the
# API, and a later expiry for a hold.

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from httpx import AsyncClient, Response

from tests.support.accounts import DbProbe

HOLDS = "/api/v1/holds"


def inDays(days: float) -> str:
    return (datetime.now(UTC) + timedelta(days=days)).isoformat()


# A hold for the customer; body adds or overrides fields (customerId too).
async def createHold(
    client: AsyncClient, customer: int, rollIds: list[int], **body: Any
) -> Response:
    payload = {
        "clientRequestId": str(uuid.uuid4()),
        "customerId": customer,
        "rollIds": rollIds,
        "expiresAt": inDays(1),
    } | body
    return await client.post(HOLDS, json=payload)


async def madeHold(client: AsyncClient, customerId: int, rollIds: list[int]) -> dict[str, Any]:
    response = await createHold(client, customerId, rollIds)
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


async def hold(client: AsyncClient, holdId: int) -> dict[str, Any]:
    response = await client.get(f"{HOLDS}/{holdId}")
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


async def listHolds(client: AsyncClient, **params: Any) -> dict[str, Any]:
    response = await client.get(HOLDS, params=params)
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


async def release(client: AsyncClient, holdId: int, **body: Any) -> Response:
    body.setdefault("version", (await hold(client, holdId))["version"])
    body.setdefault("reason", "Customer changed the order")
    return await client.post(f"{HOLDS}/{holdId}/release", json=body)


async def addRolls(client: AsyncClient, holdId: int, rollIds: list[int], **body: Any) -> Response:
    body.setdefault("version", (await hold(client, holdId))["version"])
    return await client.post(f"{HOLDS}/{holdId}/rolls", json={"rollIds": rollIds, **body})


async def change(client: AsyncClient, holdId: int, **body: Any) -> Response:
    body.setdefault("version", (await hold(client, holdId))["version"])
    return await client.patch(f"{HOLDS}/{holdId}", json=body)


# Moves the hold's expiry into the past, as if its time ran out.
async def expireNow(db: DbProbe, holdId: int) -> None:
    await db.execute(
        "UPDATE holds SET expires_at = now() - interval '1 minute',"
        " created_at = now() - interval '2 days' WHERE id = $1",
        holdId,
    )
