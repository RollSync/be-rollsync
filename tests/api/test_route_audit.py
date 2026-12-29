# GET /audit: admins only, newest first, and each filter narrows the list.

from httpx import AsyncClient

from tests.support.accounts import DbProbe, SeededUser, nameOf

AUDIT = "/api/v1/audit"


async def addEntry(db: DbProbe, entry: tuple[int | None, str, str, str]) -> None:
    userId, action, entityType, summary = entry
    await db.execute(
        "INSERT INTO audit_log (user_id, action, entity_type, entity_id, summary, changes, ip)"
        ' VALUES ($1, $2, $3, 7, $4, \'{"role": {"old": "staff", "new": "viewer"}}\','
        " '192.168.1.24')",
        userId,
        action,
        entityType,
        summary,
    )


async def items(client: AsyncClient, query: str = "") -> list[dict[str, object]]:
    response = await client.get(f"{AUDIT}{query}")
    assert response.status_code == 200, response.text
    found: list[dict[str, object]] = response.json()["data"]["items"]
    return found


async def testOnlyAdminsSeeTheAuditLog(staffClient: AsyncClient) -> None:
    assert (await staffClient.get(AUDIT)).status_code == 403


async def testEntriesAreNewestFirstWithTheirUser(
    adminClient: AsyncClient, admin: SeededUser, db: DbProbe
) -> None:
    await addEntry(db, (None, "customer.update", "customer", "Customer renamed"))
    await addEntry(db, (admin.id, "user.update", "user", "Changed a role"))
    response = (await adminClient.get(AUDIT)).json()["data"]
    newest = response["items"][0]
    assert newest["summary"] == "Changed a role"
    assert newest["user"] == {"id": admin.id, "fullName": nameOf(admin)}
    assert newest["changes"] == {"role": {"old": "staff", "new": "viewer"}}
    assert newest["ip"] == "192.168.1.24"
    system = next(item for item in response["items"] if item["summary"] == "Customer renamed")
    assert system["user"] is None
    assert response["total"] >= 2


async def testFiltersNarrowTheList(
    adminClient: AsyncClient, admin: SeededUser, db: DbProbe
) -> None:
    await addEntry(db, (None, "customer.update", "customer", "Discount for Metro 100% set"))
    await addEntry(db, (admin.id, "user.update", "user", "Changed a role"))
    systemOnly = await items(adminClient, "?system=true")
    assert {item["summary"] for item in systemOnly} == {"Discount for Metro 100% set"}
    byUser = await items(adminClient, f"?userId={admin.id}&entityType=user")
    assert [item["action"] for item in byUser] == ["user.update"]
    assert len(await items(adminClient, "?search=100%25")) == 1
    assert await items(adminClient, "?search=1%25%25") == []
    assert len(await items(adminClient, "?action=customer.update&entityId=7")) == 1
    assert await items(adminClient, "?since=2999-01-01T00:00:00Z") == []


async def testFiltersThatContradictEachOtherAreRefused(adminClient: AsyncClient) -> None:
    both = await adminClient.get(f"{AUDIT}?system=true&userId=1")
    assert both.status_code == 400
    assert both.json()["data"]["errors"][0]["field"] == "userId"
    backwards = await adminClient.get(
        f"{AUDIT}?since=2026-12-21T00:00:00Z&until=2026-12-20T00:00:00Z"
    )
    assert backwards.status_code == 400


async def testAnUnknownAreaIsRefused(adminClient: AsyncClient) -> None:
    assert (await adminClient.get(f"{AUDIT}?entityType=spaceship")).status_code == 400


async def testEachEntryNamesItsRecordAsItIsCalledNow(
    adminClient: AsyncClient, admin: SeededUser, db: DbProbe, masters: dict[str, int]
) -> None:
    sessionId = await db.fetchval(
        "SELECT id FROM sessions WHERE user_id = $1 ORDER BY id DESC LIMIT 1", admin.id
    )
    records = [
        ("supplier", masters["mill"], "Supplier touched"),
        ("user", admin.id, "User touched"),
        ("roll", 987654, "Roll that is gone"),
        ("settings", None, "Settings touched"),
        ("session", sessionId, "Signed in"),
    ]
    for area, recordId, summary in records:
        await db.execute(
            "INSERT INTO audit_log (action, entity_type, entity_id, summary)"
            " VALUES ('test.touch', $1, $2, $3)",
            area,
            recordId,
            summary,
        )
    await db.execute("UPDATE suppliers SET name = 'Mill A Pvt' WHERE id = $1", masters["mill"])
    labels = {
        item["summary"]: item["entityLabel"]
        for item in await items(adminClient, "?action=test.touch")
    }
    assert labels == {
        "Supplier touched": "Mill A Pvt",
        "User touched": nameOf(admin),
        "Roll that is gone": None,
        "Settings touched": None,
        # A sign-in is named by who signed in.
        "Signed in": nameOf(admin),
    }


async def testAOneRecordPageNamesTheRecordEvenWithNoEntries(
    adminClient: AsyncClient, masters: dict[str, int]
) -> None:
    response = await adminClient.get(
        f"{AUDIT}?entityType=supplier&entityId={masters['other']}&action=none.such"
    )
    page = response.json()["data"]
    assert (page["items"], page["recordLabel"]) == ([], "Mill B")
    everything = (await adminClient.get(AUDIT)).json()["data"]
    assert everything["recordLabel"] is None
    gone = (await adminClient.get(f"{AUDIT}?entityType=roll&entityId=987654")).json()["data"]
    assert gone["recordLabel"] is None
