# Reads run-time settings (app_settings rows an admin can change).

from abc import ABC, abstractmethod

from app.core.errors.domain import InternalError
from app.repositories.repo_settings import SettingsRepositoryInf


class SettingsServiceInf(ABC):
    @abstractmethod
    async def getInt(self, key: str) -> int: ...


class SettingsService(SettingsServiceInf):
    def __init__(self, settings: SettingsRepositoryInf) -> None:
        self.settings = settings

    # The setting as a whole number. Raises InternalError when the row is
    # missing or isn't a number (a migration seeds every key the code reads).
    async def getInt(self, key: str) -> int:
        value = await self.settings.getValue(key)
        if isinstance(value, bool) or not isinstance(value, int):
            raise InternalError(f"Setting {key} is missing or not a whole number")
        return value
