# GET and PATCH /settings: admins only, every value checked against its rule,
# saving needs a fresh 2FA code, and each save is audited once.

from typing import Any

import pytest
from httpx import AsyncClient

from app.constants.const_settings import SETTING_RULES
from tests.support.accounts import DbProbe, SeededUser, nameOf

SETTINGS = "/api/v1/settings"


def valueOf(body: dict[str, Any], key: str) -> Any:
    return next(item["value"] for item in body["data"]["items"] if item["key"] == key)


async def testEverySeededSettingHasARule(adminClient: AsyncClient, db: DbProbe) -> None:
    keys = {row["key"] for row in await db.fetch("SELECT key FROM app_settings")}
    assert keys == set(SETTING_RULES)
    body = (await adminClient.get(SETTINGS)).json()
    quiet = next(item for item in body["data"]["items"] if item["key"] == "quiet_hours")
    assert (quiet["value"], quiet["kind"], quiet["updatedBy"]) == (
        "21:00-07:00",
        "timeWindow",
        None,
    )
    assert body["data"]["lastChange"] is None


async def testOnlyAdminsSeeSettings(staffClient: AsyncClient) -> None:
    assert (await staffClient.get(SETTINGS)).status_code == 403
    assert (
        await staffClient.patch(SETTINGS, json={"values": {"ocr_enabled": False}})
    ).status_code == 403


async def testAdminSavesSeveralSettingsAtOnce(
    adminClient: AsyncClient, admin: SeededUser, db: DbProbe
) -> None:
    change = {"quiet_hours": "22:00-06:00", "hold_default_days": 3, "ocr_enabled": True}
    response = await adminClient.patch(SETTINGS, json={"values": change})
    assert response.status_code == 200, response.text
    body = response.json()
    assert valueOf(body, "quiet_hours") == "22:00-06:00"
    assert valueOf(body, "hold_default_days") == 3
    assert body["data"]["lastChange"]["by"] == {"id": admin.id, "fullName": nameOf(admin)}
    audit = await db.fetch(
        "SELECT summary, changes FROM audit_log WHERE action = 'settings.update'"
    )
    assert len(audit) == 1
    assert audit[0]["summary"] == "Changed 2 settings: hold_default_days, quiet_hours"
    assert "ocr_enabled" not in audit[0]["changes"]


async def testSavingTheSameValuesChangesNothing(adminClient: AsyncClient, db: DbProbe) -> None:
    response = await adminClient.patch(SETTINGS, json={"values": {"ocr_enabled": True}})
    assert response.status_code == 200
    assert await db.fetchval("SELECT count(*) FROM audit_log WHERE action = 'settings.update'") == 0


@pytest.mark.parametrize(
    ("values", "field", "reason"),
    [
        ({"no_such_setting": 1}, "no_such_setting", "Unknown setting"),
        ({"hold_default_days": 0}, "hold_default_days", "Must be at least 1"),
        ({"hold_default_days": 2.5}, "hold_default_days", "Must be a whole number"),
        ({"offer_gst_pct": "18"}, "offer_gst_pct", "Must be a number"),
        ({"ocr_enabled": "yes"}, "ocr_enabled", "Must be true or false"),
        ({"quiet_hours": "9pm-7am"}, "quiet_hours", "Is not in the right format"),
        ({"roll_number_mode": "other"}, "roll_number_mode", "Must be one of: mill, own"),
        ({"email_from": "not an address"}, "email_from", "Is not in the right format"),
        ({"write_off_reasons": "Damaged"}, "write_off_reasons", "Must be a list of texts"),
        ({"write_off_reasons": ["Lost", 3]}, "write_off_reasons", "Must be a list of texts"),
        ({"write_off_reasons": []}, "write_off_reasons", "Add at least one"),
        ({"write_off_reasons": ["a"] * 21}, "write_off_reasons", "Must have at most 20"),
        ({"write_off_reasons": ["Lost", " "]}, "write_off_reasons", "Items can't be empty"),
        (
            {"write_off_reasons": ["x" * 41]},
            "write_off_reasons",
            "Each item must be at most 40 characters",
        ),
        (
            {"write_off_reasons": ["Lost", " lost "]},
            "write_off_reasons",
            "Each item must be different",
        ),
    ],
)
async def testBadValuesAreRefusedAndNothingIsSaved(
    adminClient: AsyncClient, db: DbProbe, values: dict[str, Any], field: str, reason: str
) -> None:
    body = {"values": {**values, "digest_time": "09:00"}}
    response = await adminClient.patch(SETTINGS, json=body)
    assert response.status_code == 400
    assert response.json()["data"]["errors"] == [{"field": field, "reason": reason}]
    assert (
        await db.fetchval("SELECT value FROM app_settings WHERE key = 'digest_time'") == '"08:00"'
    )


async def testSavingNeedsAFreshTwoFactorCode(adminClient: AsyncClient, db: DbProbe) -> None:
    await db.ageStepUp(60)
    response = await adminClient.patch(SETTINGS, json={"values": {"hold_default_days": 4}})
    assert (response.status_code, response.json()["code"]) == (403, "STEP_UP_REQUIRED")


async def testAnEmptyChangeIsRefused(adminClient: AsyncClient) -> None:
    assert (await adminClient.patch(SETTINGS, json={"values": {}})).status_code == 400


async def testAListSettingIsSavedTrimmedAndUsedByWriteOff(
    adminClient: AsyncClient,
) -> None:
    listed = (await adminClient.get(SETTINGS)).json()
    reasons = next(item for item in listed["data"]["items"] if item["key"] == "write_off_reasons")
    assert (reasons["kind"], reasons["maxItems"], reasons["maxLength"]) == ("list", 20, 40)
    change = {"write_off_reasons": [" Burnt ", "Other"]}
    response = await adminClient.patch(SETTINGS, json={"values": change})
    assert valueOf(response.json(), "write_off_reasons") == ["Burnt", "Other"]
    offered = (await adminClient.get("/api/v1/rolls/write-off-reasons")).json()["data"]
    assert offered == {"reasons": ["Burnt", "Other"], "noteRequiredFor": ["Other"]}
