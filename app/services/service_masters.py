# Master lists: customers and suppliers (id-keyed, names unique ignoring case
# and outer spaces) and films and treatments (keyed by a name that never
# changes, since rolls refer to it). One generic service per kind; each list is
# built from it in dependencies/deps_masters.py.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_audit import ACTION_MASTER_CREATE, ACTION_MASTER_UPDATE, AuditEntity
from app.core.auth import Actor
from app.core.database import transaction
from app.core.errors.domain import ConflictError, ResourceNotFound
from app.core.pagination import Page, PageParams, PageResult
from app.models.model_masters import Customer, Film, Supplier, Treatment
from app.repositories.repo_masters import NamedRepositoryInf, PartyRepositoryInf
from app.schemas.schema_masters import MasterFilters
from app.services.service_audit import AuditEntry, AuditServiceInf, changedFields


# What differs between two lists of the same kind: its audit entity type,
# the name used in messages, and its row and output types.
@dataclass(frozen=True)
class MasterKind[RowT, OutT: BaseModel]:
    entityType: AuditEntity
    label: str
    rowType: type[RowT]
    outType: type[OutT]


@dataclass(frozen=True)
class MasterChange[KeyT]:
    key: KeyT
    body: BaseModel


@dataclass(frozen=True)
class PartyServiceDependencies[PartyT: (Customer, Supplier), OutT: BaseModel]:
    session: AsyncSession
    rows: PartyRepositoryInf[PartyT]
    audit: AuditServiceInf
    kind: MasterKind[PartyT, OutT]


@dataclass(frozen=True)
class NamedServiceDependencies[NamedT: (Film, Treatment), OutT: BaseModel]:
    session: AsyncSession
    rows: NamedRepositoryInf[NamedT]
    audit: AuditServiceInf
    kind: MasterKind[NamedT, OutT]


class MasterServiceInf[KeyT, OutT: BaseModel](ABC):
    @abstractmethod
    async def listRows(self, filters: MasterFilters, params: PageParams) -> Page[OutT]: ...

    @abstractmethod
    async def getRow(self, key: KeyT) -> OutT: ...

    @abstractmethod
    async def create(self, actor: Actor, body: BaseModel) -> OutT: ...

    @abstractmethod
    async def update(self, actor: Actor, change: MasterChange[KeyT]) -> OutT: ...


# Films and treatments can also be read whole, to check names against.
class NamedServiceInf[OutT: BaseModel](MasterServiceInf[str, OutT]):
    @abstractmethod
    async def allRows(self) -> list[OutT]: ...


# Customers and suppliers.
class PartyService[PartyT: (Customer, Supplier), OutT: BaseModel](MasterServiceInf[int, OutT]):
    def __init__(self, dependencies: PartyServiceDependencies[PartyT, OutT]) -> None:
        self.session = dependencies.session
        self.rows: PartyRepositoryInf[PartyT] = dependencies.rows
        self.audit = dependencies.audit
        self.kind: MasterKind[PartyT, OutT] = dependencies.kind

    async def listRows(self, filters: MasterFilters, params: PageParams) -> Page[OutT]:
        async with transaction(self.session):
            result = await self.rows.pageRows(filters, params)
        return pageOf(self.kind, result, params)

    async def getRow(self, key: int) -> OutT:
        async with transaction(self.session):
            row = await self.rows.getById(key)
        if row is None:
            raise ResourceNotFound(f"{self.kind.label} not found")
        return self.kind.outType.model_validate(row)

    # Add a row. Raises ConflictError when the name is taken.
    async def create(self, actor: Actor, body: BaseModel) -> OutT:
        values = body.model_dump()
        async with transaction(self.session):
            await self.ensureNameFree(values["name"], None)
            row = await self.rows.add(self.kind.rowType(**values))
            entry = AuditEntry(
                action=ACTION_MASTER_CREATE,
                entityType=self.kind.entityType,
                entityId=row.id,
                summary=f"Added {self.kind.label.lower()} {row.name}",
            )
            await self.audit.record(actor, entry)
            return self.kind.outType.model_validate(row)

    # Change the sent fields. Raises ResourceNotFound and ConflictError (name taken).
    async def update(self, actor: Actor, change: MasterChange[int]) -> OutT:
        sent = change.body.model_dump(exclude_unset=True)
        async with transaction(self.session):
            row = await self.rows.getById(change.key, forUpdate=True)
            if row is None:
                raise ResourceNotFound(f"{self.kind.label} not found")
            if "name" in sent:
                await self.ensureNameFree(sent["name"], row.id)
            changes = applyFields(row, sent)
            if changes:
                entry = AuditEntry(
                    action=ACTION_MASTER_UPDATE,
                    entityType=self.kind.entityType,
                    entityId=row.id,
                    summary=f"Changed {self.kind.label.lower()} {row.name}",
                    changes=changes,
                )
                await self.audit.record(actor, entry)
            return self.kind.outType.model_validate(await self.rows.reload(row))

    async def ensureNameFree(self, name: str, exceptId: int | None) -> None:
        if await self.rows.nameTaken(name, exceptId):
            raise ConflictError(f"A {self.kind.label.lower()} with this name already exists")


# Films and treatments. Their key is the name, which the audit log keeps in
# the summary (its entity_id column holds numeric ids only).
class NamedService[NamedT: (Film, Treatment), OutT: BaseModel](NamedServiceInf[OutT]):
    def __init__(self, dependencies: NamedServiceDependencies[NamedT, OutT]) -> None:
        self.session = dependencies.session
        self.rows: NamedRepositoryInf[NamedT] = dependencies.rows
        self.audit = dependencies.audit
        self.kind: MasterKind[NamedT, OutT] = dependencies.kind

    async def listRows(self, filters: MasterFilters, params: PageParams) -> Page[OutT]:
        async with transaction(self.session):
            result = await self.rows.pageRows(filters, params)
        return pageOf(self.kind, result, params)

    async def allRows(self) -> list[OutT]:
        async with transaction(self.session):
            rows = await self.rows.allRows()
        return [self.kind.outType.model_validate(row) for row in rows]

    async def getRow(self, key: str) -> OutT:
        async with transaction(self.session):
            row = await self.rows.getByName(key)
        if row is None:
            raise ResourceNotFound(f"{self.kind.label} not found")
        return self.kind.outType.model_validate(row)

    # Add a row. Raises ConflictError when the name exists.
    async def create(self, actor: Actor, body: BaseModel) -> OutT:
        values = body.model_dump()
        async with transaction(self.session):
            if await self.rows.getByName(values["name"]) is not None:
                raise ConflictError(f"A {self.kind.label.lower()} with this name already exists")
            row = await self.rows.add(self.kind.rowType(**values))
            entry = AuditEntry(
                action=ACTION_MASTER_CREATE,
                entityType=self.kind.entityType,
                entityId=None,
                summary=f"Added {self.kind.label.lower()} {row.name}",
            )
            await self.audit.record(actor, entry)
            return self.kind.outType.model_validate(row)

    # Change the sent fields (never the name). Raises ResourceNotFound.
    async def update(self, actor: Actor, change: MasterChange[str]) -> OutT:
        sent = change.body.model_dump(exclude_unset=True)
        async with transaction(self.session):
            row = await self.rows.getByName(change.key, forUpdate=True)
            if row is None:
                raise ResourceNotFound(f"{self.kind.label} not found")
            changes = applyFields(row, sent)
            if changes:
                entry = AuditEntry(
                    action=ACTION_MASTER_UPDATE,
                    entityType=self.kind.entityType,
                    entityId=None,
                    summary=f"Changed {self.kind.label.lower()} {row.name}",
                    changes=changes,
                )
                await self.audit.record(actor, entry)
            return self.kind.outType.model_validate(await self.rows.reload(row))


# Set the sent fields on the row; returns what changed, for the audit log.
def applyFields(row: object, sent: dict[str, Any]) -> dict[str, Any]:
    old = {field: getattr(row, field) for field in sent}
    for field, value in sent.items():
        setattr(row, field, value)
    return changedFields(old, sent)


def pageOf[RowT, OutT: BaseModel](
    kind: MasterKind[RowT, OutT], result: PageResult[RowT], params: PageParams
) -> Page[OutT]:
    items = [kind.outType.model_validate(row) for row in result.items]
    return Page[OutT].build(PageResult(items=items, total=result.total), params)
