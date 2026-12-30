# The Overview, the Reports tabs and the scheduled summaries against a real
# database: the cards and lists, what needs attention by role, closing stock
# live, rebuilt from movements and read from the month-end snapshot, period
# summaries, the daily digest (admins by default, once a day) and the
# snapshot job.

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient

from app.core.config import Settings
from app.core.database import Database
from app.dependencies.deps_alerts import buildDigestService, buildStockSnapshotService
from tests.api.test_route_inwards import setSetting
from tests.api.test_route_rolls import ROWS, receive, rollIds
from tests.support.accounts import DbProbe, SeededUser
from tests.support.dispatch import madeDispatch
from tests.support.holds import madeHold

API = "/api/v1"
XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@pytest.fixture
async def stock(staffClient: AsyncClient, masters: dict[str, int], db: DbProbe) -> dict[str, int]:
    await receive(staffClient, masters["mill"], *ROWS)
    return await rollIds(db)


def localToday(settings: Settings) -> date:
    return datetime.now(ZoneInfo(settings.timezone)).date()


async def got(client: AsyncClient, path: str, **params: Any) -> dict[str, Any]:
    response = await client.get(f"{API}{path}", params=params)
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


# Every roll arrived `days` ago (its receiving movement and its inward).
async def receivedDaysAgo(db: DbProbe, days: int) -> None:
    await db.execute("UPDATE roll_movements SET at = at - make_interval(days => $1)", days)
    await db.execute("UPDATE inwards SET received_on = received_on - $1::int", days)


async def testTheOverviewShowsTodayAtAGlance(
    staffClient: AsyncClient,
    viewerClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
) -> None:
    await madeHold(staffClient, customers["prime"], [stock["S 1"]])
    await madeDispatch(staffClient, customers["apex"], [stock["S 3"]])
    overview = await got(viewerClient, "/overview")
    cards = overview["cards"]
    assert (cards["inStock"]["rolls"], cards["available"]["rolls"]) == (2, 1)
    assert (cards["onHold"]["rolls"], cards["onHold"]["holds"]) == (1, 1)
    assert cards["dispatchedThisMonth"]["rolls"] == 1
    assert [item["customer"] for item in overview["recentDispatches"]] == ["Apex Packaging"]
    assert [item["film"] for item in overview["availableByFilm"]] == ["BOPP"]
    summary = await viewerClient.get(f"{API}/overview/summary.xlsx")
    assert summary.status_code == 200
    assert summary.headers["content-type"].startswith(XLSX_MEDIA_TYPE)
    attention = await got(viewerClient, "/overview/attention")
    assert attention == {"items": [], "total": 0}


async def testClosingStockLiveIsGroupedAndFiltered(
    staffClient: AsyncClient, stock: dict[str, int], settings: Settings
) -> None:
    today = localToday(settings).isoformat()
    bySpec = await got(staffClient, "/reports/closing-stock", asOn=today)
    assert (bySpec["source"], bySpec["total"]["rolls"], bySpec["total"]["specs"]) == ("live", 3, 3)
    assert [group["label"] for group in bySpec["groups"]] == ["BOPP", "PET"]
    byFilm = await got(staffClient, "/reports/closing-stock", asOn=today, groupBy="film")
    assert all(group["rows"] == [] for group in byFilm["groups"])
    bySupplier = await got(staffClient, "/reports/closing-stock", asOn=today, groupBy="supplier")
    assert [group["label"] for group in bySupplier["groups"]] == ["Mill A"]
    onlyPet = await got(staffClient, "/reports/closing-stock", asOn=today, film="PET")
    assert onlyPet["total"]["rolls"] == 1
    future = (localToday(settings) + timedelta(days=1)).isoformat()
    refused = await staffClient.get(f"{API}/reports/closing-stock", params={"asOn": future})
    assert refused.status_code == 400
    sheet = await staffClient.get(f"{API}/reports/closing-stock.xlsx", params={"asOn": today})
    assert sheet.headers["content-type"].startswith(XLSX_MEDIA_TYPE)


async def testPastClosingStockComesFromMovementsOrTheMonthEndSnapshot(
    staffClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
    database: Database,
    settings: Settings,
    db: DbProbe,
) -> None:
    await receivedDaysAgo(db, 70)
    await madeDispatch(staffClient, customers["apex"], [stock["S 2"]])
    today = localToday(settings)
    yesterday = await got(
        staffClient, "/reports/closing-stock", asOn=(today - timedelta(days=1)).isoformat()
    )
    assert (yesterday["source"], yesterday["total"]["rolls"]) == ("history", 3)
    live = await got(staffClient, "/reports/closing-stock", asOn=today.isoformat())
    assert live["total"]["rolls"] == 2
    async with database.sessionFactory() as session:
        written = await buildStockSnapshotService(session, settings).snapshotDue()
    assert written == 3
    async with database.sessionFactory() as session:
        assert await buildStockSnapshotService(session, settings).snapshotDue() == 0
    monthEnd = (today.replace(day=1) - timedelta(days=1)).isoformat()
    fromSnapshot = await got(staffClient, "/reports/closing-stock", asOn=monthEnd)
    assert (fromSnapshot["source"], fromSnapshot["total"]["rolls"]) == ("snapshot", 3)
    bySupplier = await got(staffClient, "/reports/closing-stock", asOn=monthEnd, groupBy="supplier")
    assert (bySupplier["source"], bySupplier["total"]["rolls"]) == ("history", 3)


async def testPeriodSummariesOfDispatchesAndInwards(
    staffClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
    settings: Settings,
) -> None:
    await madeDispatch(staffClient, customers["apex"], [stock["S 1"], stock["S 2"]])
    today = localToday(settings)
    period = {"dateFrom": today.replace(day=1).isoformat(), "dateTo": today.isoformat()}
    dispatches = await got(staffClient, "/reports/dispatches", **period)
    assert [(row["label"], row["documents"], row["rolls"]) for row in dispatches["rows"]] == [
        ("Apex Packaging", 1, 2)
    ]
    bySpec = await got(staffClient, "/reports/dispatches", **period, groupBy="spec")
    assert (len(bySpec["rows"]), bySpec["total"]["documents"]) == (2, 1)
    inwards = await got(staffClient, "/reports/inwards", **period, groupBy="film")
    assert [(row["label"], row["rolls"]) for row in inwards["rows"]] == [("BOPP", 2), ("PET", 1)]
    tooLong = {"dateFrom": (today - timedelta(days=400)).isoformat(), "dateTo": today.isoformat()}
    assert (await staffClient.get(f"{API}/reports/inwards", params=tooLong)).status_code == 400
    sheet = await staffClient.get(f"{API}/reports/dispatches.xlsx", params=period)
    assert sheet.headers["content-type"].startswith(XLSX_MEDIA_TYPE)


async def testTheDigestGoesToAdminsOnceADay(
    staffClient: AsyncClient,
    stock: dict[str, int],
    admin: SeededUser,
    viewer: SeededUser,
    database: Database,
    settings: Settings,
    db: DbProbe,
) -> None:
    now = datetime.now(ZoneInfo(settings.timezone))
    await setSetting(db, "digest_time", now.strftime("%H:%M"))
    async with database.sessionFactory() as session:
        assert await buildDigestService(session, settings).sendDue() == 1
    async with database.sessionFactory() as session:
        assert await buildDigestService(session, settings).sendDue() == 0
    rows = await db.fetch(
        "SELECT to_address, payload FROM notification_outbox WHERE kind = 'digest'"
    )
    assert [row["to_address"] for row in rows] == ["admin@example.com"]
    assert '"countsLine"' in rows[0]["payload"]
    prefs = await staffClient.get(f"{API}/me/notifications")
    digest = next(kind for kind in prefs.json()["data"]["kinds"] if kind["kind"] == "digest")
    assert [choice["enabled"] for choice in digest["choices"]] == [False]


async def testTheDigestWaitsForItsTimeAndCanBeTurnedOff(
    admin: SeededUser, database: Database, settings: Settings, db: DbProbe
) -> None:
    later = datetime.now(ZoneInfo(settings.timezone)) + timedelta(hours=2)
    await setSetting(db, "digest_time", later.strftime("%H:%M"))
    async with database.sessionFactory() as session:
        assert await buildDigestService(session, settings).sendDue() == 0
    await setSetting(db, "digest_time", datetime.now(ZoneInfo(settings.timezone)).strftime("%H:%M"))
    await setSetting(db, "digest_enabled", False)
    async with database.sessionFactory() as session:
        assert await buildDigestService(session, settings).sendDue() == 0
