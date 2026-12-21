import pyotp
from httpx import AsyncClient

from tests.conftest import ClientFactory
from tests.support.accounts import DbProbe, SeededUser, UserSeed, signIn, totpCode

BASE = "/api/v1/auth/2fa"
ME = "/api/v1/auth/me"


async def startLogin(client: AsyncClient, user: SeededUser) -> str:
    response = await client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": user.password}
    )
    assert response.status_code == 200
    stage: str = response.json()["data"]["stage"]
    return stage


async def turnOnTwoFactor(client: AsyncClient) -> tuple[str, list[str]]:
    secret = (await client.post(f"{BASE}/setup")).json()["data"]["secret"]
    enabled = await client.post(f"{BASE}/enable", json={"code": pyotp.TOTP(secret).now()})
    assert enabled.status_code == 200, enabled.text
    return secret, enabled.json()["data"]["codes"]


async def testAdminWithoutTwoFactorMustSetItUpFirst(client: AsyncClient, db: DbProbe) -> None:
    admin = await db.addUser(UserSeed(email="boss@example.com", role="admin"))
    assert await startLogin(client, admin) == "mfaSetupRequired"
    blocked = await client.get("/api/v1/users")
    assert (blocked.status_code, blocked.json()["data"]["stage"]) == (403, "mfaSetupRequired")
    setup = (await client.post(f"{BASE}/setup")).json()["data"]
    assert setup["otpauthUri"].startswith("otpauth://totp/RollSync:boss%40example.com")
    oldToken = client.cookies.get("rs_session")
    _, codes = await turnOnTwoFactor(client)
    assert len(codes) == 10 and len(set(codes)) == 10
    assert client.cookies.get("rs_session") != oldToken
    me = (await client.get(ME)).json()["data"]
    assert (me["stage"], me["mfaEnabled"]) == ("full", True)
    assert (await client.get("/api/v1/users")).status_code == 200


async def testEnableRefusesAWrongCode(client: AsyncClient, db: DbProbe) -> None:
    admin = await db.addUser(UserSeed(email="boss@example.com", role="admin"))
    await startLogin(client, admin)
    await client.post(f"{BASE}/setup")
    response = await client.post(f"{BASE}/enable", json={"code": "000000"})
    assert (response.status_code, response.json()["code"]) == (400, "VALIDATION_ERROR")


async def testSetupIsRefusedWhenAlreadyOn(adminClient: AsyncClient) -> None:
    assert (await adminClient.post(f"{BASE}/setup")).status_code == 409


async def testPendingSessionReachesOnlyTheTwoFactorStep(
    client: AsyncClient, admin: SeededUser
) -> None:
    assert await startLogin(client, admin) == "mfaPending"
    assert (await client.get("/api/v1/customers")).status_code == 403
    assert (await client.get(ME)).json()["data"]["stage"] == "mfaPending"
    oldToken = client.cookies.get("rs_session")
    assert (
        await client.post(f"{BASE}/verify", json={"code": totpCode(admin.totpSecret or "")})
    ).status_code == 200
    assert client.cookies.get("rs_session") != oldToken
    assert (await client.get("/api/v1/customers")).status_code == 200


async def testTheTokenSeenBeforeVerifyStopsWorking(
    client: AsyncClient, newClient: ClientFactory, admin: SeededUser
) -> None:
    await startLogin(client, admin)
    pending = client.cookies.get("rs_session") or ""
    await client.post(f"{BASE}/verify", json={"code": totpCode(admin.totpSecret or "")})
    stolen = newClient()
    stolen.cookies.set("rs_session", pending)
    assert (await stolen.get(ME)).status_code == 401


async def testACodeCannotBeUsedTwice(newClient: ClientFactory, admin: SeededUser) -> None:
    code = totpCode(admin.totpSecret or "")
    first, second = newClient(), newClient()
    await startLogin(first, admin)
    await startLogin(second, admin)
    assert (await first.post(f"{BASE}/verify", json={"code": code})).status_code == 200
    assert (await second.post(f"{BASE}/verify", json={"code": code})).status_code == 400


async def testFiveWrongCodesEndTheSession(client: AsyncClient, admin: SeededUser) -> None:
    await startLogin(client, admin)
    statuses = [
        (await client.post(f"{BASE}/verify", json={"code": "000000"})).status_code for _ in range(5)
    ]
    assert statuses == [400, 400, 400, 400, 401]
    assert (await client.get(ME)).status_code == 401


async def testRecoveryCodeWorksOnce(newClient: ClientFactory, db: DbProbe) -> None:
    admin = await db.addUser(UserSeed(email="boss@example.com", role="admin"))
    setupClient = newClient()
    await startLogin(setupClient, admin)
    _, codes = await turnOnTwoFactor(setupClient)
    first, second = newClient(), newClient()
    await startLogin(first, admin)
    await startLogin(second, admin)
    typed = codes[0].upper().replace("-", " ")
    assert (await first.post(f"{BASE}/verify", json={"recoveryCode": typed})).status_code == 200
    assert (await second.post(f"{BASE}/verify", json={"recoveryCode": codes[0]})).status_code == 400
    assert (
        await db.fetchval("SELECT count(*) FROM audit_log WHERE action = 'mfa.recovery_code_used'")
        == 1
    )


async def testVerifyNeedsExactlyOneKindOfCode(client: AsyncClient, admin: SeededUser) -> None:
    await startLogin(client, admin)
    both = await client.post(
        f"{BASE}/verify", json={"code": "123456", "recoveryCode": "abcde-fghjk"}
    )
    neither = await client.post(f"{BASE}/verify", json={})
    assert both.status_code == neither.status_code == 400


async def testStepUpIsNeededAfterTheWindowAndRenewsIt(
    adminClient: AsyncClient, admin: SeededUser, db: DbProbe
) -> None:
    body = {"email": "clerk@example.com", "fullName": "Clerk", "role": "staff"}
    assert (await adminClient.post("/api/v1/users", json=body)).status_code == 200
    await db.ageStepUp(16)
    refused = await adminClient.post("/api/v1/users", json={**body, "email": "clerk2@example.com"})
    assert (refused.status_code, refused.json()["code"]) == (403, "STEP_UP_REQUIRED")
    stepUp = await adminClient.post(
        f"{BASE}/step-up", json={"code": totpCode(admin.totpSecret or "", 1)}
    )
    assert stepUp.status_code == 200
    assert (
        await adminClient.post("/api/v1/users", json={**body, "email": "clerk2@example.com"})
    ).status_code == 200


async def testNewRecoveryCodesRevokeTheOldOnes(newClient: ClientFactory, db: DbProbe) -> None:
    admin = await db.addUser(UserSeed(email="boss@example.com", role="admin"))
    http = newClient()
    await startLogin(http, admin)
    _, oldCodes = await turnOnTwoFactor(http)
    fresh = (await http.post(f"{BASE}/recovery-codes")).json()["data"]["codes"]
    assert set(fresh).isdisjoint(oldCodes)
    retry = newClient()
    await startLogin(retry, admin)
    assert (
        await retry.post(f"{BASE}/verify", json={"recoveryCode": oldCodes[1]})
    ).status_code == 400
    assert (await retry.post(f"{BASE}/verify", json={"recoveryCode": fresh[0]})).status_code == 200


async def testAdminResetsAnotherUsersTwoFactor(
    adminClient: AsyncClient, newClient: ClientFactory, db: DbProbe
) -> None:
    other = await db.addUser(UserSeed(email="second@example.com", role="admin", mfa=True))
    otherClient = newClient()
    await signIn(otherClient, other)
    assert (await adminClient.post(f"/api/v1/users/{other.id}/2fa/reset")).status_code == 200
    assert (await otherClient.get(ME)).status_code == 401
    assert await db.fetchval("SELECT count(*) FROM user_mfa WHERE user_id = $1", other.id) == 0
    row = (await db.fetch("SELECT template, to_address FROM notification_outbox"))[0]
    assert (row["template"], row["to_address"]) == ("security_mfa_reset", other.email)
    again = newClient()
    assert await startLogin(again, other) == "mfaSetupRequired"


async def testAdminCannotResetTheirOwnTwoFactor(
    adminClient: AsyncClient, admin: SeededUser
) -> None:
    assert (await adminClient.post(f"/api/v1/users/{admin.id}/2fa/reset")).status_code == 403


async def testStaffMayTurnOnTwoFactorWhenTheyWant(staffClient: AsyncClient) -> None:
    await turnOnTwoFactor(staffClient)
    assert (await staffClient.get(ME)).json()["data"]["mfaEnabled"] is True
