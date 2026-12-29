# Run-time settings (app_settings rows an admin can change): typed reads for
# the code, and the Settings screen's list and save.

import re
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_audit import ACTION_SETTINGS_UPDATE, AuditEntity
from app.constants.const_settings import (
    SETTING_BOOL,
    SETTING_CHOICE,
    SETTING_INT,
    SETTING_LIST,
    SETTING_NUMBER,
    SETTING_RULES,
    SETTING_VALUE_EMPTY,
    SETTING_VALUE_OFF,
    SETTING_VALUE_ON,
    SETTINGS_CHANGED_MANY,
    SETTINGS_CHANGED_MORE,
    SETTINGS_CHANGED_ONE,
    SETTINGS_SUMMARY_MAX_KEYS,
    SettingRule,
)
from app.core.auth import Actor
from app.core.database import transaction
from app.core.errors.domain import FieldProblem, InternalError, ValidationError
from app.pkg.utils.time import nowUtc
from app.repositories.repo_settings import SettingRow, SettingsRepositoryInf, SettingWrite
from app.schemas.schema_common import PersonOut
from app.schemas.schema_settings import LastChangeOut, SettingOut, SettingsOut
from app.services.service_audit import AuditEntry, AuditServiceInf, changedFields


@dataclass(frozen=True)
class SettingsServiceDependencies:
    session: AsyncSession
    settings: SettingsRepositoryInf
    audit: AuditServiceInf


class SettingsServiceInf(ABC):
    @abstractmethod
    async def getInt(self, key: str) -> int: ...

    @abstractmethod
    async def getNumber(self, key: str) -> Decimal: ...

    @abstractmethod
    async def getText(self, key: str) -> str: ...

    @abstractmethod
    async def getBool(self, key: str) -> bool: ...

    @abstractmethod
    async def getTextList(self, key: str) -> list[str]: ...

    @abstractmethod
    async def listSettings(self) -> SettingsOut: ...

    @abstractmethod
    async def updateSettings(self, actor: Actor, values: dict[str, Any]) -> SettingsOut: ...


class SettingsService(SettingsServiceInf):
    def __init__(self, deps: SettingsServiceDependencies) -> None:
        self.session = deps.session
        self.settings = deps.settings
        self.audit = deps.audit

    # The setting as a whole number. Raises InternalError when the row is
    # missing or isn't a number (a migration seeds every key the code reads).
    async def getInt(self, key: str) -> int:
        value = await self.settings.getValue(key)
        if isinstance(value, bool) or not isinstance(value, int):
            raise InternalError(f"Setting {key} is missing or not a whole number")
        return value

    # The setting as an exact number (whole or decimal). Raises InternalError
    # when the row is missing or isn't a number.
    async def getNumber(self, key: str) -> Decimal:
        value = await self.settings.getValue(key)
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise InternalError(f"Setting {key} is missing or not a number")
        return Decimal(str(value))

    # The setting as text. Raises InternalError when the row is missing or isn't text.
    async def getText(self, key: str) -> str:
        value = await self.settings.getValue(key)
        if not isinstance(value, str):
            raise InternalError(f"Setting {key} is missing or not text")
        return value

    # The setting as true or false. Raises InternalError when the row is missing or isn't one.
    async def getBool(self, key: str) -> bool:
        value = await self.settings.getValue(key)
        if not isinstance(value, bool):
            raise InternalError(f"Setting {key} is missing or not true/false")
        return value

    # The setting as a list of texts. Raises InternalError when the row is
    # missing or isn't one.
    async def getTextList(self, key: str) -> list[str]:
        value = await self.settings.getValue(key)
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise InternalError(f"Setting {key} is missing or not a list of texts")
        return value

    async def listSettings(self) -> SettingsOut:
        async with transaction(self.session):
            rows = await self.settings.listRows()
        return settingsOut(rows)

    # Save several settings in one transaction and one audit entry. Only
    # values that differ are written. Raises ValidationError (every bad key
    # listed in data.errors) and saves nothing when any value breaks its rule.
    async def updateSettings(self, actor: Actor, values: dict[str, Any]) -> SettingsOut:
        problems = [
            FieldProblem(key, reason)
            for key, value in values.items()
            if (reason := problemWith(key, value)) is not None
        ]
        if problems:
            raise ValidationError.ofFields(problems)
        values = {key: cleanValue(key, value) for key, value in values.items()}
        async with transaction(self.session):
            current = await self.settings.lockValues(sorted(values))
            changes = changedFields(current, values)
            now = nowUtc()
            for key in changes:
                write = SettingWrite(key=key, value=values[key], userId=actor.userId, at=now)
                await self.settings.write(write)
            if changes:
                entry = AuditEntry(
                    action=ACTION_SETTINGS_UPDATE,
                    entityType=AuditEntity.SETTINGS,
                    entityId=None,
                    summary=summaryOf(changes),
                    changes=changes,
                )
                await self.audit.record(actor, entry)
            rows = await self.settings.listRows()
        return settingsOut(rows)


# Why the value can't be saved for this key, or None when it can.
def problemWith(key: str, value: Any) -> str | None:
    rule = SETTING_RULES.get(key)
    if rule is None:
        return "Unknown setting"
    if rule.kind == SETTING_BOOL:
        return None if isinstance(value, bool) else "Must be true or false"
    if rule.kind in (SETTING_INT, SETTING_NUMBER):
        return numberProblem(rule, value)
    if rule.kind == SETTING_LIST:
        return listProblem(rule, value)
    if not isinstance(value, str):
        return "Must be text"
    if rule.kind == SETTING_CHOICE:
        return None if value in rule.choices else f"Must be one of: {', '.join(rule.choices)}"
    return textProblem(rule, value)


# The value as saved: list items lose their outer spaces. Call on a valid value.
def cleanValue(key: str, value: Any) -> Any:
    if SETTING_RULES[key].kind == SETTING_LIST:
        return [item.strip() for item in value]
    return value


def numberProblem(rule: SettingRule, value: Any) -> str | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return "Must be a number"
    if rule.kind == SETTING_INT and not isinstance(value, int):
        return "Must be a whole number"
    if rule.minimum is not None and value < rule.minimum:
        return f"Must be at least {rule.minimum:g}"
    if rule.maximum is not None and value > rule.maximum:
        return f"Must be at most {rule.maximum:g}"
    return None


# A list of 1..maxItems texts, each a valid text by the rule and none repeated
# (ignoring case and outer spaces).
def listProblem(rule: SettingRule, value: Any) -> str | None:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        return "Must be a list of texts"
    if not value:
        return "Add at least one"
    if rule.maxItems is not None and len(value) > rule.maxItems:
        return f"Must have at most {rule.maxItems}"
    if any(not item.strip() for item in value):
        return "Items can't be empty"
    if rule.maxLength is not None and any(len(item.strip()) > rule.maxLength for item in value):
        return f"Each item must be at most {rule.maxLength} characters"
    if len({item.strip().casefold() for item in value}) < len(value):
        return "Each item must be different"
    if rule.pattern is not None:
        wrong = [item for item in value if re.fullmatch(rule.pattern, item.strip()) is None]
        if wrong:
            return f'"{wrong[0].strip()}" isn\'t right. {rule.hint or "Check its format"}'
    return None


def textProblem(rule: SettingRule, value: str) -> str | None:
    if not value.strip():
        return None if rule.optional else "Must not be empty"
    if rule.maxLength is not None and len(value) > rule.maxLength:
        return f"Must be at most {rule.maxLength} characters"
    if rule.pattern is not None and re.fullmatch(rule.pattern, value) is None:
        return rule.hint or "Is not in the right format"
    return None


# "Changed quiet hours from 21:00-07:00 to 22:00-06:00", or the settings
# changed ("Changed 4 settings: a, b, c and 1 more").
def summaryOf(changes: dict[str, Any]) -> str:
    if len(changes) == 1:
        [(key, change)] = changes.items()
        return SETTINGS_CHANGED_ONE.format(
            name=nameOf(key), old=valueText(change["old"]), new=valueText(change["new"])
        )
    keys = sorted(changes)
    names = ", ".join(nameOf(key) for key in keys[:SETTINGS_SUMMARY_MAX_KEYS])
    more = len(keys) - SETTINGS_SUMMARY_MAX_KEYS
    summary = SETTINGS_CHANGED_MANY.format(count=len(keys), names=names)
    return summary + (SETTINGS_CHANGED_MORE.format(more=more) if more > 0 else "")


def nameOf(key: str) -> str:
    return key.replace("_", " ")


def valueText(value: Any) -> str:
    if isinstance(value, bool):
        return SETTING_VALUE_ON if value else SETTING_VALUE_OFF
    if value is None or value == "" or value == []:
        return SETTING_VALUE_EMPTY
    if isinstance(value, list):
        return ", ".join(str(item) for item in value)
    return str(value)


def settingsOut(rows: Sequence[SettingRow]) -> SettingsOut:
    items = [settingOut(row) for row in rows if row.setting.key in SETTING_RULES]
    changed = [item for item in items if item.updatedBy is not None]
    last = max(changed, key=lambda item: item.updatedAt, default=None)
    lastChange = None
    if last is not None and last.updatedBy is not None:
        lastChange = LastChangeOut(at=last.updatedAt, by=last.updatedBy)
    return SettingsOut(items=items, lastChange=lastChange)


def settingOut(row: SettingRow) -> SettingOut:
    setting, rule = row.setting, SETTING_RULES[row.setting.key]
    updatedBy = None
    if setting.updatedBy is not None:
        updatedBy = PersonOut(id=setting.updatedBy, fullName=row.updatedByName or "")
    return SettingOut(
        key=setting.key,
        value=setting.value,
        description=setting.description,
        kind=rule.kind,
        minimum=rule.minimum,
        maximum=rule.maximum,
        maxLength=rule.maxLength,
        maxItems=rule.maxItems,
        choices=list(rule.choices),
        optional=rule.optional,
        updatedAt=setting.updatedAt,
        updatedBy=updatedBy,
    )
