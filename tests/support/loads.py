# Helpers for the loading-list tests: starting, reading, scanning, finishing
# and finalizing lists through the API.

import uuid
from datetime import date
from typing import Any

from httpx import AsyncClient, Response

LOADS = "/api/v1/loads"


async def createLoad(client: AsyncClient, **body: Any) -> Response:
    return await client.post(LOADS, json={"clientRequestId": str(uuid.uuid4())} | body)


async def madeLoad(client: AsyncClient, **body: Any) -> dict[str, Any]:
    response = await createLoad(client, **body)
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


async def load(client: AsyncClient, loadId: int) -> dict[str, Any]:
    response = await client.get(f"{LOADS}/{loadId}")
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


# A scan of the code; body adds fields (a swap's held roll and reason, the
# phone's scan id for a retry).
async def scan(client: AsyncClient, loadId: int, code: str, **body: Any) -> Response:
    payload = {"clientScanId": str(uuid.uuid4()), "code": code} | body
    return await client.post(f"{LOADS}/{loadId}/scans", json=payload)


async def scanned(client: AsyncClient, loadId: int, code: str, **body: Any) -> dict[str, Any]:
    response = await scan(client, loadId, code, **body)
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]["scan"]
    return data


async def finish(client: AsyncClient, loadId: int) -> Response:
    version = (await load(client, loadId))["version"]
    return await client.post(f"{LOADS}/{loadId}/finish", json={"version": version})


async def finalize(client: AsyncClient, loadId: int, **body: Any) -> Response:
    payload = {
        "version": (await load(client, loadId))["version"],
        "invoiceNo": f"INV/{uuid.uuid4().hex[:6]}",
        "invoiceDate": date.today().isoformat(),
        "transporter": "Shree Logistics",
        "vehicleNo": "MH12 AB 1234",
        "lrNo": "LR-889",
    } | body
    return await client.post(f"{LOADS}/{loadId}/finalize", json=payload)


async def abandon(client: AsyncClient, loadId: int, reason: str = "Truck cancelled") -> Response:
    version = (await load(client, loadId))["version"]
    return await client.post(
        f"{LOADS}/{loadId}/abandon", json={"version": version, "reason": reason}
    )
