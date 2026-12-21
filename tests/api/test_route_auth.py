import json
from typing import Any

import pytest
from httpx import AsyncClient

from tests.conftest import ClientFactory
from tests.support.accounts import DEFAULT_PASSWORD, DbProbe, SeededUser, UserSeed, signIn

LOGIN = "/api/v1/auth/login"
ME = "/api/v1/auth/me"
LOGOUT = "/api/v1/auth/logout"
CHANGE_PASSWORD = "/api/v1/auth/change-password"
NEW_PASSWORD = "a brand new passphrase"


async def login(client: AsyncClient, email: str, password: str) -> tuple[int, dict[str, Any]]:
    response = await client.post(LOGIN, json={"email": email, "password": password})
    return response.status_code, response.json()


async def testLoginWithoutTwoFactorReachesTheFullStage(
    client: AsyncClient, staff: SeededUser
) -> None:
    me = await signIn(client, staff)
    assert (me["email"], me["role"], me["stage"]) == (staff.email, "staff", "full")
    assert "manage_users" not in me["permissions"]
    assert "receive_stock" in me["permissions"]


async def testTheCookieIsHttpOnlyAndLax(client: AsyncClient, staff: SeededUser) -> None:
    response = await client.post(LOGIN, json={"email": staff.email, "password": staff.password})
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "path=/" in cookie


async def testEmailIsMatchedWithoutCase(client: AsyncClient, staff: SeededUser) -> None:
    status, _ = await login(client, "  STAFF@Example.com ", staff.password)
    assert status == 200


@pytest.mark.parametrize("email", ["staff@example.com", "nobody@example.com"])
async def testWrongEmailAndWrongPasswordGetTheSameAnswer(
    client: AsyncClient, staff: SeededUser, email: str
) -> None:
    status, body = await login(client, email, "not the password")
    assert status == 401
    assert (body["code"], body["message"]) == ("UNAUTHORIZED", "Wrong email or password")


async def testInactiveUserCannotSignIn(client: AsyncClient, db: DbProbe) -> None:
    user = await db.addUser(UserSeed(email="gone@example.com", isActive=False))
    status, _ = await login(client, user.email, user.password)
    assert status == 401


async def testFiveFailuresLockTheEmailFromThatAddress(
    client: AsyncClient, staff: SeededUser, db: DbProbe
) -> None:
    for _ in range(5):
        assert (await login(client, staff.email, "wrong password"))[0] == 401
    status, body = await login(client, staff.email, staff.password)
    assert status == 429
    assert body["data"]["retryAfterSeconds"] > 0
    assert await db.fetchval("SELECT count(*) FROM audit_log WHERE action = 'auth.locked'") == 1


async def testSuccessClearsTheFailureCount(
    client: AsyncClient, staff: SeededUser, db: DbProbe
) -> None:
    for _ in range(4):
        await login(client, staff.email, "wrong password")
    assert (await login(client, staff.email, staff.password))[0] == 200
    assert await db.fetchval("SELECT count(*) FROM login_failures") == 0


async def testUnknownEmailsAreCountedToo(client: AsyncClient, db: DbProbe) -> None:
    for _ in range(5):
        await login(client, "ghost@example.com", "whatever password")
    assert (await login(client, "ghost@example.com", "whatever password"))[0] == 429


async def testElevenAttemptsInAMinuteAreRateLimited(client: AsyncClient) -> None:
    statuses = [
        (await login(client, f"user{index}@example.com", "wrong password"))[0]
        for index in range(11)
    ]
    assert statuses[:10] == [401] * 10
    assert statuses[10] == 429


async def testMeWithoutCookieIsUnauthorized(client: AsyncClient) -> None:
    response = await client.get(ME)
    assert (response.status_code, response.json()["code"]) == (401, "UNAUTHORIZED")


async def testLogoutEndsTheSession(staffClient: AsyncClient, newClient: ClientFactory) -> None:
    token = staffClient.cookies.get("rs_session")
    assert (await staffClient.post(LOGOUT)).status_code == 200
    replay = newClient()
    replay.cookies.set("rs_session", token or "")
    assert (await replay.get(ME)).status_code == 401


async def testIdleSessionEnds(staffClient: AsyncClient, db: DbProbe) -> None:
    await db.execute("UPDATE sessions SET last_seen_at = now() - interval '13 hours'")
    assert (await staffClient.get(ME)).status_code == 401


async def testDeactivatedUserIsSignedOutAtOnce(
    staffClient: AsyncClient, staff: SeededUser, db: DbProbe
) -> None:
    await db.execute("UPDATE users SET is_active = false WHERE id = $1", staff.id)
    assert (await staffClient.get(ME)).status_code == 401


async def testMustChangePasswordAllowsOnlyThePasswordChange(
    client: AsyncClient, db: DbProbe
) -> None:
    user = await db.addUser(UserSeed(email="new@example.com", mustChangePassword=True))
    me = await signIn(client, user)
    assert me["stage"] == "passwordChangeRequired"
    blocked = await client.get("/api/v1/customers")
    assert (blocked.status_code, blocked.json()["data"]["stage"]) == (403, "passwordChangeRequired")
    changed = await client.post(
        CHANGE_PASSWORD, json={"currentPassword": user.password, "newPassword": NEW_PASSWORD}
    )
    assert changed.status_code == 200
    assert (await client.get(ME)).json()["data"]["stage"] == "full"


@pytest.mark.parametrize(
    ("current", "new", "field"),
    [
        (DEFAULT_PASSWORD, DEFAULT_PASSWORD, "newPassword"),
        (DEFAULT_PASSWORD, "short", "newPassword"),
        (DEFAULT_PASSWORD, "x" * 73, "newPassword"),
        ("not my password", NEW_PASSWORD, "currentPassword"),
    ],
)
async def testChangePasswordRules(
    staffClient: AsyncClient, current: str, new: str, field: str
) -> None:
    response = await staffClient.post(
        CHANGE_PASSWORD, json={"currentPassword": current, "newPassword": new}
    )
    assert response.status_code == 400
    assert response.json()["data"]["errors"][0]["field"] == field


async def testChangePasswordEndsOtherSessionsAndKeepsThisOne(
    newClient: ClientFactory, staff: SeededUser
) -> None:
    first, second = newClient(), newClient()
    await signIn(first, staff)
    await signIn(second, staff)
    oldToken = first.cookies.get("rs_session")
    response = await first.post(
        CHANGE_PASSWORD, json={"currentPassword": staff.password, "newPassword": NEW_PASSWORD}
    )
    assert response.status_code == 200
    assert first.cookies.get("rs_session") != oldToken
    assert (await first.get(ME)).status_code == 200
    assert (await second.get(ME)).status_code == 401
    assert (await login(newClient(), staff.email, NEW_PASSWORD))[0] == 200


async def testSessionsListRevokeAndRevokeOthers(
    newClient: ClientFactory, staff: SeededUser
) -> None:
    first, second, third = newClient(), newClient(), newClient()
    for http in (first, second, third):
        await signIn(http, staff)
    items = (await first.get("/api/v1/auth/sessions")).json()["data"]["items"]
    assert len(items) == 3 and sum(item["isCurrent"] for item in items) == 1
    other = next(item["id"] for item in items if not item["isCurrent"])
    assert (await first.post(f"/api/v1/auth/sessions/{other}/revoke")).status_code == 200
    assert (await first.post(f"/api/v1/auth/sessions/{other}/revoke")).status_code == 404
    revoked = (await first.post("/api/v1/auth/sessions/revoke-others")).json()["data"]["revoked"]
    assert revoked == 1
    assert [(await http.get(ME)).status_code for http in (first, second, third)].count(200) == 1


async def testCannotRevokeSomeoneElsesSession(
    staffClient: AsyncClient, viewerClient: AsyncClient
) -> None:
    viewerSessions = (await viewerClient.get("/api/v1/auth/sessions")).json()["data"]["items"]
    response = await staffClient.post(f"/api/v1/auth/sessions/{viewerSessions[0]['id']}/revoke")
    assert response.status_code == 404


async def testNewDeviceEmailIsQueuedOnlyForAnUnseenBrowser(
    newClient: ClientFactory, staff: SeededUser, db: DbProbe
) -> None:
    await signIn(newClient(), staff)
    await signIn(newClient(), staff)
    assert await db.fetchval("SELECT count(*) FROM notification_outbox") == 0
    other = newClient()
    other.headers["user-agent"] = "Another Browser/1.0"
    await signIn(other, staff)
    rows = await db.fetch(
        "SELECT kind, channel, template, to_address, payload FROM notification_outbox"
    )
    assert [(row["kind"], row["channel"], row["template"], row["to_address"]) for row in rows] == [
        ("security", "email", "security_new_device", staff.email)
    ]
    assert json.loads(rows[0]["payload"])["device"] == "Another Browser/1.0"


async def testLoginIsAudited(client: AsyncClient, staff: SeededUser, db: DbProbe) -> None:
    await signIn(client, staff)
    actions = await db.fetch("SELECT action, user_id FROM audit_log ORDER BY id")
    assert [(row["action"], row["user_id"]) for row in actions] == [("auth.login", staff.id)]
