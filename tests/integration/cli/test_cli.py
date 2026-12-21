# The server commands (python -m app.cli …) against a real database: what they
# print, their exit code, and what they change.

import getpass
from collections.abc import Iterator

import pytest
from httpx import AsyncClient

from app import cli
from app.core.config import Settings
from tests.support.accounts import DEFAULT_PASSWORD, DbProbe, SeededUser, UserSeed

ADMIN_EMAIL = "owner@example.com"


@pytest.fixture(autouse=True)
def useTestSettings(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    monkeypatch.setattr(cli, "getSettings", lambda: settings)


def typePasswords(monkeypatch: pytest.MonkeyPatch, *answers: str) -> None:
    typed: Iterator[str] = iter(answers)
    monkeypatch.setattr(getpass, "getpass", lambda prompt: next(typed))


async def testCreateAdminAddsAnAdminWhoMustSetUpTwoFactor(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    db: DbProbe,
    client: AsyncClient,
) -> None:
    typePasswords(monkeypatch, DEFAULT_PASSWORD, DEFAULT_PASSWORD)
    argv = ["create-admin", "--email", " Owner@Example.com ", "--name", " Shop Owner "]
    assert await cli.main(argv) == 0
    assert f"Admin {ADMIN_EMAIL} added" in capsys.readouterr().out
    rows = await db.fetch("SELECT role, full_name, must_change_password FROM users")
    assert [tuple(row.values()) for row in rows] == [("admin", "Shop Owner", False)]
    audit = await db.fetch("SELECT action, user_id FROM audit_log")
    assert [tuple(row.values()) for row in audit] == [("user.create", None)]
    login = await client.post(
        "/api/v1/auth/login", json={"email": ADMIN_EMAIL, "password": DEFAULT_PASSWORD}
    )
    assert login.json()["data"]["stage"] == "mfaSetupRequired"


@pytest.mark.parametrize(
    ("passwords", "error"),
    [
        ((DEFAULT_PASSWORD, "something else"), "The two passwords differ"),
        (("short", "short"), "at least 10 characters"),
    ],
)
async def testCreateAdminRefusesABadPassword(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    db: DbProbe,
    passwords: tuple[str, str],
    error: str,
) -> None:
    typePasswords(monkeypatch, *passwords)
    assert await cli.main(["create-admin", "--email", ADMIN_EMAIL, "--name", "Owner"]) == 1
    assert error in capsys.readouterr().err
    assert await db.fetchval("SELECT count(*) FROM users") == 0


async def testCreateAdminRefusesAnEmailInUse(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], db: DbProbe
) -> None:
    await db.addUser(UserSeed(email=ADMIN_EMAIL, role="staff"))
    typePasswords(monkeypatch, DEFAULT_PASSWORD, DEFAULT_PASSWORD)
    assert await cli.main(["create-admin", "--email", ADMIN_EMAIL, "--name", "Owner"]) == 1
    assert "Error:" in capsys.readouterr().err
    assert await db.fetchval("SELECT count(*) FROM users") == 1


async def testResetTwoFactorSignsTheUserOutAndEmailsThem(
    capsys: pytest.CaptureFixture[str], db: DbProbe, adminClient: AsyncClient, admin: SeededUser
) -> None:
    assert await cli.main(["reset-2fa", "--email", admin.email.upper()]) == 0
    assert f"2FA reset for {admin.email}" in capsys.readouterr().out
    assert await db.fetchval("SELECT count(*) FROM user_mfa") == 0
    assert (await adminClient.get("/api/v1/auth/me")).status_code == 401
    outbox = await db.fetch("SELECT template, to_address FROM notification_outbox")
    assert [tuple(row.values()) for row in outbox] == [("security_mfa_reset", admin.email)]
    audit = await db.fetch("SELECT user_id FROM audit_log WHERE action = 'mfa.reset'")
    assert [row["user_id"] for row in audit] == [None]


async def testResetTwoFactorForAnUnknownEmailFails(capsys: pytest.CaptureFixture[str]) -> None:
    assert await cli.main(["reset-2fa", "--email", "nobody@example.com"]) == 1
    assert "No user with email nobody@example.com" in capsys.readouterr().err
