# Run-time settings (app_settings).

from abc import ABC, abstractmethod
from typing import Any

from sqlalchemy import select

from app.models.model_settings import AppSetting
from app.repositories.base_repository import BaseRepository


class SettingsRepositoryInf(ABC):
    @abstractmethod
    async def getValue(self, key: str) -> Any | None: ...


class SettingsRepository(BaseRepository[AppSetting], SettingsRepositoryInf):
    model = AppSetting

    # The setting's JSON value, or None when the key doesn't exist.
    async def getValue(self, key: str) -> Any | None:
        return await self.session.scalar(select(AppSetting.value).where(AppSetting.key == key))
