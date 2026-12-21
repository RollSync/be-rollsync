# Admin commands run on the server, for when nobody can sign in:
#   python -m app.cli create-admin --email a@b.com --name "Full Name"   (asks for the password)
#   python -m app.cli reset-2fa --email a@b.com
# Both are audited with no user (the system).

import argparse
import asyncio
import getpass
import sys
from collections.abc import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Actor
from app.core.config import Settings, getSettings
from app.core.database import Database
from app.core.errors.base import AppException
from app.core.logs import LogOptions, getLogger, initLogger
from app.dependencies.deps_common import (
    getAuditService,
    getNotifyService,
    getSessionService,
    getSettingsService,
)
from app.dependencies.deps_mfa import getMfaCodeTools, getMfaService
from app.dependencies.deps_users import getUserService
from app.schemas.schema_common import normalizeEmail
from app.services.service_mfa import MfaServiceInf
from app.services.service_users import AdminAccount, UserServiceInf

Command = Callable[[argparse.Namespace, AsyncSession, Settings], Awaitable[str]]


def buildUserService(session: AsyncSession, settings: Settings) -> UserServiceInf:
    audit = getAuditService(session)
    sessions = getSessionService(session, settings, getSettingsService(session))
    return getUserService(session, sessions, audit)


def buildMfaService(session: AsyncSession, settings: Settings) -> MfaServiceInf:
    audit = getAuditService(session)
    sessions = getSessionService(session, settings, getSettingsService(session))
    users = getUserService(session, sessions, audit)
    tools = getMfaCodeTools(settings)
    return getMfaService(
        session, sessions, users, audit, getNotifyService(session, settings), tools
    )


# The password, typed twice without echo. Raises AppException when the two differ.
def askPassword() -> str:
    first = getpass.getpass("Password: ")
    if first != getpass.getpass("Password again: "):
        raise AppException("The two passwords differ")
    return first


async def createAdmin(args: argparse.Namespace, session: AsyncSession, settings: Settings) -> str:
    account = AdminAccount(
        email=normalizeEmail(args.email.strip()), fullName=args.name.strip(), password=askPassword()
    )
    user = await buildUserService(session, settings).createAdmin(account)
    return f"Admin {user.email} added (id {user.id}). They set up 2FA at first sign-in."


async def resetMfa(args: argparse.Namespace, session: AsyncSession, settings: Settings) -> str:
    email = normalizeEmail(args.email.strip())
    found = await buildUserService(session, settings).findForLogin(email)
    if found is None:
        raise AppException(f"No user with email {email}")
    await buildMfaService(session, settings).resetForUser(
        Actor(userId=None, ip=None), found.user.id
    )
    return f"2FA reset for {email}. They set it up again at next sign-in."


def parseArgs(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    admin = commands.add_parser("create-admin", help="add an admin account")
    admin.add_argument("--email", required=True)
    admin.add_argument("--name", required=True)
    admin.set_defaults(run=createAdmin)
    reset = commands.add_parser("reset-2fa", help="turn off a user's 2FA")
    reset.add_argument("--email", required=True)
    reset.set_defaults(run=resetMfa)
    return parser.parse_args(argv)


async def main(argv: list[str]) -> int:
    args = parseArgs(argv)
    settings = getSettings()
    initLogger(LogOptions.fromSettings(settings))
    database = Database(settings, getLogger("app.cli"))
    command: Command = args.run
    try:
        async with database.sessionFactory() as session:
            print(await command(args, session, settings))
    except (AppException, ValueError) as err:
        print(f"Error: {err}", file=sys.stderr)
        return 1
    finally:
        await database.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
