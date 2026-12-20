# Authenticator-app secrets and recovery codes (user_mfa, user_recovery_codes).

from abc import ABC, abstractmethod
from datetime import datetime
from typing import cast

from sqlalchemy import Table, delete, func, or_, update
from sqlalchemy.dialects.postgresql import insert

from app.models.model_users import UserMfa, UserRecoveryCode
from app.repositories.base_repository import BaseRepository


class MfaRepositoryInf(ABC):
    @abstractmethod
    async def getForUser(self, userId: int) -> UserMfa | None: ...

    @abstractmethod
    async def saveUnconfirmedSecret(self, userId: int, sealed: bytes) -> None: ...

    @abstractmethod
    async def claimStep(self, userId: int, step: int, now: datetime) -> bool: ...

    @abstractmethod
    async def deleteForUser(self, userId: int) -> None: ...

    @abstractmethod
    async def replaceRecoveryCodes(
        self, userId: int, hashes: list[bytes], now: datetime
    ) -> None: ...

    @abstractmethod
    async def useRecoveryCode(self, userId: int, codeHash: bytes, now: datetime) -> bool: ...


class MfaRepository(BaseRepository[UserMfa], MfaRepositoryInf):
    model = UserMfa

    async def getForUser(self, userId: int) -> UserMfa | None:
        return await self.session.get(UserMfa, userId)

    # Start (or restart) setup with a new secret that isn't turned on yet.
    async def saveUnconfirmedSecret(self, userId: int, sealed: bytes) -> None:
        table = cast(Table, UserMfa.__table__)
        statement = (
            insert(table)
            .values(user_id=userId, secret_encrypted=sealed)
            .on_conflict_do_update(
                index_elements=["user_id"],
                set_={
                    "secret_encrypted": sealed,
                    "enabled_at": None,
                    "last_used_step": None,
                    "updated_at": func.now(),
                },
            )
        )
        await self.session.execute(statement)

    # Accept a code's time step once: only a step newer than the last one used
    # wins, in one statement, so a code can't be replayed even by two parallel
    # requests. Also turns 2FA on the first time.
    async def claimStep(self, userId: int, step: int, now: datetime) -> bool:
        statement = (
            update(UserMfa)
            .where(
                UserMfa.userId == userId,
                or_(UserMfa.lastUsedStep.is_(None), UserMfa.lastUsedStep < step),
            )
            .values(lastUsedStep=step, enabledAt=func.coalesce(UserMfa.enabledAt, now))
            .returning(UserMfa.userId)
        )
        return (await self.session.execute(statement)).first() is not None

    # A 2FA reset: the secret and every recovery code are removed for good.
    async def deleteForUser(self, userId: int) -> None:
        await self.session.execute(
            delete(UserRecoveryCode).where(UserRecoveryCode.userId == userId)
        )
        await self.session.execute(delete(UserMfa).where(UserMfa.userId == userId))

    # Revoke the unused codes and store the new batch.
    async def replaceRecoveryCodes(self, userId: int, hashes: list[bytes], now: datetime) -> None:
        await self.session.execute(
            update(UserRecoveryCode)
            .where(
                UserRecoveryCode.userId == userId,
                UserRecoveryCode.usedAt.is_(None),
                UserRecoveryCode.revokedAt.is_(None),
            )
            .values(revokedAt=now)
        )
        self.session.add_all(UserRecoveryCode(userId=userId, codeHash=item) for item in hashes)
        await self.session.flush()

    # Spend a code once (one statement, so two parallel uses can't both win).
    async def useRecoveryCode(self, userId: int, codeHash: bytes, now: datetime) -> bool:
        statement = (
            update(UserRecoveryCode)
            .where(
                UserRecoveryCode.userId == userId,
                UserRecoveryCode.codeHash == codeHash,
                UserRecoveryCode.usedAt.is_(None),
                UserRecoveryCode.revokedAt.is_(None),
            )
            .values(usedAt=now)
            .returning(UserRecoveryCode.id)
        )
        return (await self.session.execute(statement)).first() is not None
