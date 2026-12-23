from typing import Any

import pytest
from httpx import AsyncClient

from tests.conftest import ClientFactory
from tests.support.accounts import DbProbe, SeededUser

USERS = "/api/v1/users"


async def addUser(client: AsyncClient, email: str, role: str = "staff") -> dict[str, Any]:
    response = await client.post(
        USERS, json={"email": email, "fullName": "New Person", "role": role}
    )
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


async def testCreateGivesATemporaryPasswordThatMustBeChanged(
    adminClient: AsyncClient, newClient: ClientFactory, db: DbProbe
) -> None:
    created = await addUser(adminClient, "Clerk@Example.com")
    assert created["user"]["email"] == "clerk@example.com"
    assert created["user"]["mustChangePassword"] is True
    fresh = newClient()
    login = await fresh.post(
        "/api/v1/auth/login",
        json={"email": "clerk@example.com", "password": created["temporaryPassword"]},
    )
    assert login.json()["data"]["stage"] == "passwordChangeRequired"
    audit = await db.fetchval("SELECT count(*) FROM audit_log WHERE action = 'user.create'")
    assert audit == 1


async def testDuplicateEmailIsAConflict(adminClient: AsyncClient, staff: SeededUser) -> None:
    response = await adminClient.post(
        USERS, json={"email": "STAFF@example.com", "fullName": "X", "role": "staff"}
    )
    assert (response.status_code, response.json()["code"]) == (409, "CONFLICT")


@pytest.mark.parametrize(
    "body",
    [
        {"email": "not-an-email", "fullName": "X", "role": "staff"},
        {"email": "a@b.com", "fullName": "", "role": "staff"},
        {"email": "a@b.com", "fullName": "X", "role": "owner"},
        {"email": "a@b.com", "fullName": "X", "role": "staff", "isAdmin": True},
    ],
)
async def testCreateValidatesTheBody(adminClient: AsyncClient, body: dict[str, Any]) -> None:
    assert (await adminClient.post(USERS, json=body)).status_code == 400


async def testListFiltersAndPages(
    adminClient: AsyncClient, staff: SeededUser, viewer: SeededUser
) -> None:
    everyone = (await adminClient.get(USERS)).json()["data"]
    assert (everyone["total"], everyone["page"], everyone["pages"]) == (3, 1, 1)
    staffOnly = (await adminClient.get(USERS, params={"role": "staff"})).json()["data"]["items"]
    assert [item["email"] for item in staffOnly] == [staff.email]
    searched = (await adminClient.get(USERS, params={"search": "VIEW"})).json()["data"]["items"]
    assert [item["email"] for item in searched] == [viewer.email]
    paged = (await adminClient.get(USERS, params={"limit": "1", "page": "2"})).json()["data"]
    assert (len(paged["items"]), paged["pages"]) == (1, 3)
    admins = (await adminClient.get(USERS, params={"role": "admin"})).json()["data"]["items"]
    assert admins[0]["mfaEnabled"] is True


async def testStaffCannotManageUsers(staffClient: AsyncClient, viewer: SeededUser) -> None:
    assert (await staffClient.get(USERS)).status_code == 403
    assert (await staffClient.get("/api/v1/roles")).status_code == 403
    assert (await staffClient.post(f"{USERS}/{viewer.id}/unlock")).status_code == 403


async def testViewerCannotManageUsers(viewerClient: AsyncClient) -> None:
    assert (await viewerClient.get(USERS)).status_code == 403


async def testUpdateChangesFieldsAndAuditsOldAndNew(
    adminClient: AsyncClient, staff: SeededUser, db: DbProbe
) -> None:
    response = await adminClient.patch(
        f"{USERS}/{staff.id}", json={"role": "viewer", "fullName": "Renamed"}
    )
    assert response.status_code == 200
    assert (response.json()["data"]["role"], response.json()["data"]["fullName"]) == (
        "viewer",
        "Renamed",
    )
    changes = await db.fetchval("SELECT changes FROM audit_log WHERE action = 'user.update'")
    assert '"role": {"new": "viewer", "old": "staff"}' in changes


async def testRoleChangeAppliesToTheNextRequest(
    adminClient: AsyncClient, staffClient: AsyncClient, staff: SeededUser
) -> None:
    assert (await staffClient.post("/api/v1/customers", json={"name": "Acme"})).status_code == 200
    await adminClient.patch(f"{USERS}/{staff.id}", json={"role": "viewer"})
    assert (await staffClient.post("/api/v1/customers", json={"name": "Beta"})).status_code == 403


async def testDeactivatingSignsTheUserOut(
    adminClient: AsyncClient, staffClient: AsyncClient, staff: SeededUser
) -> None:
    assert (
        await adminClient.patch(f"{USERS}/{staff.id}", json={"isActive": False})
    ).status_code == 200
    assert (await staffClient.get("/api/v1/auth/me")).status_code == 401


@pytest.mark.parametrize("body", [{"role": "staff"}, {"isActive": False}])
async def testAdminCannotDemoteOrDeactivateThemselves(
    adminClient: AsyncClient, admin: SeededUser, body: dict[str, Any]
) -> None:
    assert (await adminClient.patch(f"{USERS}/{admin.id}", json=body)).status_code == 403


async def testUpdateRefusesATakenEmailAndUnknownUser(
    adminClient: AsyncClient, staff: SeededUser, viewer: SeededUser
) -> None:
    taken = await adminClient.patch(f"{USERS}/{staff.id}", json={"email": viewer.email})
    assert taken.status_code == 409
    assert (await adminClient.patch(f"{USERS}/999999", json={"fullName": "X"})).status_code == 404


@pytest.mark.parametrize("body", [{}, {"role": None}, {"fullName": None}])
async def testUpdateNeedsSomethingToChange(
    adminClient: AsyncClient, staff: SeededUser, body: dict[str, Any]
) -> None:
    assert (await adminClient.patch(f"{USERS}/{staff.id}", json=body)).status_code == 400


async def testResetPasswordSignsTheUserOut(
    adminClient: AsyncClient, staffClient: AsyncClient, staff: SeededUser, newClient: ClientFactory
) -> None:
    response = await adminClient.post(f"{USERS}/{staff.id}/reset-password")
    temporary = response.json()["data"]["temporaryPassword"]
    assert (await staffClient.get("/api/v1/auth/me")).status_code == 401
    fresh = newClient()
    login = await fresh.post(
        "/api/v1/auth/login", json={"email": staff.email, "password": temporary}
    )
    assert login.json()["data"]["stage"] == "passwordChangeRequired"


async def testAdminCannotResetTheirOwnPassword(adminClient: AsyncClient, admin: SeededUser) -> None:
    assert (await adminClient.post(f"{USERS}/{admin.id}/reset-password")).status_code == 403


async def lockedUntilOf(client: AsyncClient, user: SeededUser) -> str | None:
    users = (await client.get(f"{USERS}?search={user.email}")).json()["data"]["items"]
    lockedUntil: str | None = users[0]["lockedUntil"]
    return lockedUntil


async def testUsersAreNotLockedAfterFewerThanFiveWrongPasswords(
    adminClient: AsyncClient, newClient: ClientFactory, staff: SeededUser
) -> None:
    client = newClient()
    for _ in range(4):
        await client.post(
            "/api/v1/auth/login", json={"email": staff.email, "password": "wrong password"}
        )
    assert await lockedUntilOf(adminClient, staff) is None


async def testUnlockClearsEveryLockOnTheEmail(
    adminClient: AsyncClient, newClient: ClientFactory, staff: SeededUser
) -> None:
    locked = newClient()
    for _ in range(5):
        await locked.post(
            "/api/v1/auth/login", json={"email": staff.email, "password": "wrong password"}
        )
    blocked = await locked.post(
        "/api/v1/auth/login", json={"email": staff.email, "password": staff.password}
    )
    assert blocked.status_code == 429
    assert await lockedUntilOf(adminClient, staff) is not None
    response = await adminClient.post(f"{USERS}/{staff.id}/unlock")
    assert response.json()["data"]["cleared"] == 1
    assert await lockedUntilOf(adminClient, staff) is None
    again = await locked.post(
        "/api/v1/auth/login", json={"email": staff.email, "password": staff.password}
    )
    assert again.status_code == 200


async def testRolesListsEveryRoleWithItsPermissions(adminClient: AsyncClient) -> None:
    roles = (await adminClient.get("/api/v1/roles")).json()["data"]["items"]
    byRole = {role["role"]: {item["permission"] for item in role["permissions"]} for role in roles}
    assert set(byRole) == {"admin", "staff", "viewer"}
    assert "manage_users" in byRole["admin"] and "manage_users" not in byRole["staff"]
    assert byRole["viewer"] < byRole["staff"] < byRole["admin"]
