# Who needs 2FA follows the mfa_mode setting: off (no code at sign-in or
# before risky actions, even from users who set it up), admins (today's
# rule), everyone (staff must set it up too); /auth/me says which.

from typing import Any

from httpx import AsyncClient

from tests.api.test_route_inwards import setSetting
from tests.support.accounts import DbProbe, SeededUser, UserSeed

LOGIN = "/api/v1/auth/login"
ME = "/api/v1/auth/me"


async def passwordOnly(client: AsyncClient, user: SeededUser) -> dict[str, Any]:
    response = await client.post(LOGIN, json={"email": user.email, "password": user.password})
    assert response.status_code == 200, response.text
    data: dict[str, Any] = (await client.get(ME)).json()["data"]
    return data


async def testWithTwoFactorOffNoCodeIsAskedFor(
    client: AsyncClient, admin: SeededUser, db: DbProbe
) -> None:
    await setSetting(db, "mfa_mode", "off")
    me = await passwordOnly(client, admin)
    assert (me["stage"], me["mfaMode"], me["mfaEnabled"]) == ("full", "off", True)
    await db.ageStepUp(60)
    response = await client.patch("/api/v1/settings", json={"values": {"hold_default_days": 5}})
    assert response.status_code == 200, response.text


async def testAdminsModeAsksAdminsOnly(
    newClient: Any, admin: SeededUser, staff: SeededUser, db: DbProbe
) -> None:
    adminMe = await passwordOnly(newClient(), admin)
    assert (adminMe["stage"], adminMe["mfaMode"]) == ("mfaPending", "admins")
    newAdmin = await db.addUser(UserSeed(email="new@example.com", role="admin"))
    assert (await passwordOnly(newClient(), newAdmin))["stage"] == "mfaSetupRequired"
    assert (await passwordOnly(newClient(), staff))["stage"] == "full"


async def testEveryoneModeAsksStaffToSetItUp(
    client: AsyncClient, staff: SeededUser, db: DbProbe
) -> None:
    await setSetting(db, "mfa_mode", "everyone")
    assert (await passwordOnly(client, staff))["stage"] == "mfaSetupRequired"
