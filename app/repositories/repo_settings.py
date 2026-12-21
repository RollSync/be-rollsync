# Run-time settings (app_settings).

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select, update

from app.models.model_settings import AppSetting
from app.models.model_users import User
from app.repositories.base_repository import BaseRepository


# A setting with the name of whoever changed it last (None = never changed by a person).
@dataclass(frozen=True)
class SettingRow:
    setting: AppSetting
    updatedByName: str | None


# A new value for one setting, saved by a user at a time.
@dataclass(frozen=True)
class SettingWrite:
    key: str
    value: Any
    userId: int | None
    at: datetime


class SettingsRepositoryInf(ABC):
    @abstractmethod
    async def getValue(self, key: str) -> Any | None: ...

    @abstractmethod
    async def listRows(self) -> Sequence[SettingRow]: ...

    @abstractmethod
    async def lockValues(self, keys: Sequence[str]) -> dict[str, Any]: ...

    @abstractmethod
    async def write(self, change: SettingWrite) -> None: ...


class SettingsRepository(BaseRepository[AppSetting], SettingsRepositoryInf):
    model = AppSetting

    # The setting's JSON value, or None when the key doesn't exist.
    async def getValue(self, key: str) -> Any | None:
        return await self.session.scalar(select(AppSetting.value).where(AppSetting.key == key))

    async def listRows(self) -> Sequence[SettingRow]:
        statement = (
            select(AppSetting, User.fullName)
            .outerjoin(User, User.id == AppSetting.updatedBy)
            .order_by(AppSetting.key)
        )
        return [
            SettingRow(setting=setting, updatedByName=name)
            for setting, name in await self.session.execute(statement)
        ]

    # The current values of these keys (key -> value), locked in key order
    # until the transaction ends, so two admins saving at once don't lose a change.
    async def lockValues(self, keys: Sequence[str]) -> dict[str, Any]:
        statement = (
            select(AppSetting.key, AppSetting.value)
            .where(AppSetting.key.in_(keys))
            .order_by(AppSetting.key)
            .with_for_update()
        )
        return {key: value for key, value in await self.session.execute(statement)}

    async def write(self, change: SettingWrite) -> None:
        await self.session.execute(
            update(AppSetting)
            .where(AppSetting.key == change.key)
            .values(value=change.value, updatedBy=change.userId, updatedAt=change.at)
        )
