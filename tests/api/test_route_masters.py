import json
from typing import Any

import pytest
from httpx import AsyncClient

from tests.support.accounts import DbProbe

API = "/api/v1"


async def testCustomerLifecycle(staffClient: AsyncClient, db: DbProbe) -> None:
    created = await staffClient.post(
        f"{API}/customers",
        json={
            "name": "  Acme Films ",
            "gstin": "27abcde1234f1z5",
            "email": " Buyer@Acme.in ",
            "city": "Pune",
        },
    )
    assert created.status_code == 200, created.text
    customer = created.json()["data"]
    assert (customer["name"], customer["gstin"], customer["email"]) == (
        "Acme Films",
        "27ABCDE1234F1Z5",
        "buyer@acme.in",
    )
    customerId = customer["id"]
    updated = await staffClient.patch(
        f"{API}/customers/{customerId}", json={"city": None, "isActive": False}
    )
    assert (updated.json()["data"]["city"], updated.json()["data"]["isActive"]) == (None, False)
    fetched = await staffClient.get(f"{API}/customers/{customerId}")
    assert fetched.json()["data"]["name"] == "Acme Films"
    actions = await db.fetch("SELECT action, entity_type, entity_id FROM audit_log ORDER BY id")
    assert [(row["action"], row["entity_type"]) for row in actions[-2:]] == [
        ("master.create", "customer"),
        ("master.update", "customer"),
    ]


async def testPartyNamesAreUniqueIgnoringCaseAndSpaces(staffClient: AsyncClient) -> None:
    assert (await staffClient.post(f"{API}/customers", json={"name": "Acme"})).status_code == 200
    duplicate = await staffClient.post(f"{API}/customers", json={"name": " ACME "})
    assert (duplicate.status_code, duplicate.json()["code"]) == (409, "CONFLICT")
    other = (await staffClient.post(f"{API}/customers", json={"name": "Beta"})).json()["data"]
    renamed = await staffClient.patch(f"{API}/customers/{other['id']}", json={"name": "acme"})
    assert renamed.status_code == 409
    sameName = await staffClient.patch(f"{API}/customers/{other['id']}", json={"name": "Beta"})
    assert sameName.status_code == 200


@pytest.mark.parametrize(
    "body",
    [
        {"name": ""},
        {"name": "X", "gstin": "TOO-SHORT"},
        {"name": "X", "email": "nope"},
        {"name": "X", "isActive": False, "unknown": 1},
    ],
)
async def testCustomerBodyIsValidated(staffClient: AsyncClient, body: dict[str, Any]) -> None:
    assert (await staffClient.post(f"{API}/customers", json=body)).status_code == 400


async def testPatchCannotClearTheName(staffClient: AsyncClient) -> None:
    created = (await staffClient.post(f"{API}/suppliers", json={"name": "Mill"})).json()["data"]
    response = await staffClient.patch(f"{API}/suppliers/{created['id']}", json={"name": None})
    assert response.status_code == 400


async def testListSearchesFiltersAndPages(staffClient: AsyncClient) -> None:
    for name in ("Alpha", "Beta", "Alphabet"):
        await staffClient.post(f"{API}/suppliers", json={"name": name})
    page = (await staffClient.get(f"{API}/suppliers", params={"search": "alpha"})).json()["data"]
    assert [item["name"] for item in page["items"]] == ["Alpha", "Alphabet"]
    limited = (await staffClient.get(f"{API}/suppliers", params={"limit": "2"})).json()["data"]
    assert (limited["total"], limited["pages"], len(limited["items"])) == (3, 2, 2)


async def testViewerReadsButCannotChange(
    viewerClient: AsyncClient, staffClient: AsyncClient
) -> None:
    await staffClient.post(f"{API}/customers", json={"name": "Acme"})
    assert (await viewerClient.get(f"{API}/customers")).json()["data"]["total"] == 1
    assert (await viewerClient.post(f"{API}/customers", json={"name": "Nope"})).status_code == 403
    assert (await viewerClient.post(f"{API}/films", json={"name": "BOPP"})).status_code == 403


async def testStaffCannotManageFilms(staffClient: AsyncClient) -> None:
    assert (await staffClient.post(f"{API}/films", json={"name": "BOPP"})).status_code == 403


async def testFilmLifecycleKeepsTheName(adminClient: AsyncClient, db: DbProbe) -> None:
    created = await adminClient.post(
        f"{API}/films", json={"name": "BOPP", "densityGCm3": "0.910", "packingTolerancePct": "2.5"}
    )
    assert created.status_code == 200, created.text
    assert (await adminClient.post(f"{API}/films", json={"name": "BOPP"})).status_code == 409
    updated = await adminClient.patch(f"{API}/films/BOPP", json={"densityGCm3": "0.92"})
    assert updated.json()["data"]["densityGCm3"] == "0.920"
    renamed = await adminClient.patch(f"{API}/films/BOPP", json={"name": "PET"})
    assert renamed.status_code == 400
    assert (await adminClient.get(f"{API}/films/NOPE")).status_code == 404
    [entry] = await db.fetch(
        "SELECT summary, changes FROM audit_log WHERE action = 'master.update'"
    )
    assert entry["summary"] == "Changed film BOPP"
    assert json.loads(entry["changes"]) == {"densityGCm3": {"old": "0.910", "new": "0.92"}}


@pytest.mark.parametrize(
    "body",
    [
        {"name": "X", "densityGCm3": "0"},
        {"name": "X", "densityGCm3": "1.2345"},
        {"name": "X", "packingTolerancePct": "100"},
        {"name": "X", "packingTolerancePct": "-1"},
    ],
)
async def testFilmNumbersAreChecked(adminClient: AsyncClient, body: dict[str, Any]) -> None:
    assert (await adminClient.post(f"{API}/films", json=body)).status_code == 400


async def testTreatments(adminClient: AsyncClient, viewerClient: AsyncClient) -> None:
    assert (await adminClient.post(f"{API}/treatments", json={"name": "Corona"})).status_code == 200
    off = await adminClient.patch(f"{API}/treatments/Corona", json={"isActive": False})
    assert off.json()["data"] == {"name": "Corona", "isActive": False}
    listed = await viewerClient.get(f"{API}/treatments", params={"isActive": "false"})
    assert [item["name"] for item in listed.json()["data"]["items"]] == ["Corona"]


async def testMissingRowsAreNotFound(staffClient: AsyncClient) -> None:
    assert (await staffClient.get(f"{API}/customers/12345")).status_code == 404
    assert (
        await staffClient.patch(f"{API}/suppliers/12345", json={"name": "X"})
    ).status_code == 404


async def testMastersNeedASession(client: AsyncClient) -> None:
    assert (await client.get(f"{API}/customers")).status_code == 401
