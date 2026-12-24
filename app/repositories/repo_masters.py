# Master lists: customers, suppliers, films and treatments.

from abc import ABC, abstractmethod
from collections.abc import Sequence

from sqlalchemy import func, select

from app.core.pagination import PageParams, PageResult
from app.models.model_masters import Customer, Film, Supplier, Treatment
from app.repositories.base_repository import BaseRepository, containsPattern
from app.schemas.schema_masters import MasterFilters


class PartyRepositoryInf[PartyT](ABC):
    @abstractmethod
    async def getById(self, rowId: int, forUpdate: bool = False) -> PartyT | None: ...

    @abstractmethod
    async def nameTaken(self, name: str, exceptId: int | None) -> bool: ...

    @abstractmethod
    async def pageRows(self, filters: MasterFilters, params: PageParams) -> PageResult[PartyT]: ...

    @abstractmethod
    async def add(self, row: PartyT) -> PartyT: ...

    @abstractmethod
    async def reload(self, row: PartyT) -> PartyT: ...


class NamedRepositoryInf[NamedT](ABC):
    @abstractmethod
    async def getByName(self, name: str, forUpdate: bool = False) -> NamedT | None: ...

    @abstractmethod
    async def allRows(self) -> Sequence[NamedT]: ...

    @abstractmethod
    async def pageRows(self, filters: MasterFilters, params: PageParams) -> PageResult[NamedT]: ...

    @abstractmethod
    async def add(self, row: NamedT) -> NamedT: ...

    @abstractmethod
    async def reload(self, row: NamedT) -> NamedT: ...


# The list query shared by every master list: search by name, active or not, by name.
class MasterRepository[MasterT: (Customer, Supplier, Film, Treatment)](BaseRepository[MasterT]):
    async def pageRows(self, filters: MasterFilters, params: PageParams) -> PageResult[MasterT]:
        statement = select(self.model)
        if filters.search:
            statement = statement.where(self.model.name.ilike(containsPattern(filters.search)))
        if filters.isActive is not None:
            statement = statement.where(self.model.isActive.is_(filters.isActive))
        return await self.page(statement.order_by(self.model.name), params)


# Customers and suppliers: an id, and a name unique ignoring case and outer spaces.
class PartyRepository[PartyT: (Customer, Supplier)](
    MasterRepository[PartyT], PartyRepositoryInf[PartyT]
):
    async def getById(self, rowId: int, forUpdate: bool = False) -> PartyT | None:
        return await self.get(rowId, forUpdate)

    async def nameTaken(self, name: str, exceptId: int | None) -> bool:
        statement = select(self.model.id).where(
            func.lower(func.btrim(self.model.name)) == name.strip().lower()
        )
        if exceptId is not None:
            statement = statement.where(self.model.id != exceptId)
        return (await self.session.scalar(statement.limit(1))) is not None


class CustomerRepository(PartyRepository[Customer]):
    model = Customer


class SupplierRepository(PartyRepository[Supplier]):
    model = Supplier


# Films and treatments: the name is the key, compared exactly as stored.
class NamedRepository[NamedT: (Film, Treatment)](
    MasterRepository[NamedT], NamedRepositoryInf[NamedT]
):
    async def getByName(self, name: str, forUpdate: bool = False) -> NamedT | None:
        return await self.get(name, forUpdate)

    # Every row, active or not, by name (the lists are short).
    async def allRows(self) -> Sequence[NamedT]:
        return await self.list(orderBy=(self.model.name,))


class FilmRepository(NamedRepository[Film]):
    model = Film


class TreatmentRepository(NamedRepository[Treatment]):
    model = Treatment
