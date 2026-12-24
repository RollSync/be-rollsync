# Drafts of inwards being received from a file (inward_drafts) and, in their
# own repository, the drafts' rows (inward_draft_rows). Rows are read in
# batches by row number and let go of once saved, so a big file never sits in
# memory whole.

from abc import ABC, abstractmethod
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    ColumnElement,
    Integer,
    Numeric,
    Select,
    and_,
    cast,
    delete,
    func,
    literal,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, aggregate_order_by

from app.constants.const_inward import MILL_WEIGHT_FIELD, DraftStatus
from app.core.pagination import PageParams, PageResult
from app.models.model_inwards import InwardDraft, InwardDraftRow
from app.models.model_masters import Supplier
from app.repositories.base_repository import BaseRepository, rowCount

# Weights add up as kg to 2 decimals, like the rolls' weights.
WEIGHT_TOTAL = Numeric(14, 2)
# An empty list of notes: the row has no problem (or no warning).
NO_NOTES = cast(literal("[]"), JSONB)


# A draft with its supplier's name.
@dataclass(frozen=True)
class DraftWithSupplier:
    draft: InwardDraft
    supplierName: str


# What the review screen counts over a draft's rows.
@dataclass(frozen=True)
class DraftCounts:
    rowCount: int
    problemRows: int
    warningRows: int
    attentionRows: int
    unweighedRows: int
    totalMillWeightKg: Decimal


# A roll number on more than one row of a file: its first two rows.
@dataclass(frozen=True)
class RepeatedRows:
    first: int
    second: int

    # The row the given row repeats: the second for the first, else the first.
    def otherThan(self, rowNo: int) -> int:
        return self.second if rowNo == self.first else self.first


# Drafts left behind: still 'reading' since readingBefore (the server stopped
# mid-file), or 'ready' and untouched since readyBefore.
@dataclass(frozen=True)
class StaleDrafts:
    readingBefore: datetime
    readyBefore: datetime
    limit: int


# One page of a draft's rows; attentionOnly keeps rows with a problem or warning.
@dataclass(frozen=True)
class DraftRowsQuery:
    draftId: int
    attentionOnly: bool
    params: PageParams


# Up to `limit` rows after row number `afterRowNo`, in row order.
@dataclass(frozen=True)
class RowBatchQuery:
    draftId: int
    afterRowNo: int
    limit: int


class InwardDraftRepositoryInf(ABC):
    @abstractmethod
    async def add(self, row: InwardDraft) -> InwardDraft: ...

    @abstractmethod
    async def reload(self, row: InwardDraft) -> InwardDraft: ...

    @abstractmethod
    async def getDraft(self, draftId: int, forUpdate: bool = False) -> InwardDraft | None: ...

    @abstractmethod
    async def draftWithSupplier(self, draftId: int) -> DraftWithSupplier | None: ...

    @abstractmethod
    async def pageReady(self, userId: int, params: PageParams) -> PageResult[DraftWithSupplier]: ...

    @abstractmethod
    async def countOpen(self, userId: int) -> int: ...

    @abstractmethod
    async def markReady(self, draftId: int) -> None: ...

    @abstractmethod
    async def touch(self, draftId: int) -> None: ...

    @abstractmethod
    async def deleteDraft(self, draftId: int) -> int: ...

    @abstractmethod
    async def staleDrafts(self, stale: StaleDrafts) -> Sequence[InwardDraft]: ...


class DraftRowRepositoryInf(ABC):
    @abstractmethod
    async def addRows(self, rows: Sequence[InwardDraftRow]) -> None: ...

    @abstractmethod
    async def rowBatch(self, query: RowBatchQuery) -> Sequence[InwardDraftRow]: ...

    @abstractmethod
    async def rowsWithKeys(
        self, draftId: int, keys: Collection[str]
    ) -> Sequence[InwardDraftRow]: ...

    @abstractmethod
    async def getRow(self, draftId: int, rowNo: int) -> InwardDraftRow | None: ...

    @abstractmethod
    async def pageRows(self, query: DraftRowsQuery) -> PageResult[InwardDraftRow]: ...

    @abstractmethod
    async def reload(self, row: InwardDraftRow) -> InwardDraftRow: ...

    @abstractmethod
    async def deleteRow(self, row: InwardDraftRow) -> None: ...

    @abstractmethod
    async def saveRows(self, rows: Sequence[InwardDraftRow]) -> None: ...

    @abstractmethod
    async def repeatedRollNumbers(
        self, draftId: int, keys: Collection[str] | None
    ) -> dict[str, RepeatedRows]: ...

    @abstractmethod
    async def counts(self, draftId: int) -> DraftCounts: ...


class InwardDraftRepository(BaseRepository[InwardDraft], InwardDraftRepositoryInf):
    model = InwardDraft

    # Always read fresh: a draft already in the session may be stale after an
    # UPDATE run as SQL (markReady, touch).
    async def getDraft(self, draftId: int, forUpdate: bool = False) -> InwardDraft | None:
        draft: InwardDraft | None = await self.session.get(
            InwardDraft, draftId, with_for_update=forUpdate, populate_existing=True
        )
        return draft

    async def draftWithSupplier(self, draftId: int) -> DraftWithSupplier | None:
        statement = (
            withSupplier()
            .where(InwardDraft.id == draftId)
            .execution_options(populate_existing=True)
        )
        found = (await self.session.execute(statement)).first()
        return DraftWithSupplier(draft=found[0], supplierName=found[1]) if found else None

    # The user's drafts that are ready for review, newest first.
    async def pageReady(self, userId: int, params: PageParams) -> PageResult[DraftWithSupplier]:
        conditions = (InwardDraft.createdBy == userId, InwardDraft.status == DraftStatus.READY)
        total = await self.session.scalar(
            select(func.count()).select_from(InwardDraft).where(*conditions)
        )
        statement = (
            withSupplier()
            .where(*conditions)
            .order_by(InwardDraft.createdAt.desc(), InwardDraft.id.desc())
            .limit(params.limit)
            .offset(params.offset)
            .execution_options(populate_existing=True)
        )
        rows = await self.session.execute(statement)
        items = [DraftWithSupplier(draft=draft, supplierName=name) for draft, name in rows]
        return PageResult(items=items, total=total or 0)

    # Drafts the user has open, whether still being read or ready.
    async def countOpen(self, userId: int) -> int:
        statement = (
            select(func.count()).select_from(InwardDraft).where(InwardDraft.createdBy == userId)
        )
        return await self.session.scalar(statement) or 0

    async def markReady(self, draftId: int) -> None:
        await self.session.execute(
            update(InwardDraft)
            .where(InwardDraft.id == draftId)
            .values(status=DraftStatus.READY, updatedAt=func.now())
        )

    # Record that the draft was worked on, which keeps the clean-up away from it.
    async def touch(self, draftId: int) -> None:
        await self.session.execute(
            update(InwardDraft).where(InwardDraft.id == draftId).values(updatedAt=func.now())
        )

    # Delete the draft and (by cascade) its rows. Returns how many drafts went.
    async def deleteDraft(self, draftId: int) -> int:
        result = await self.session.execute(delete(InwardDraft).where(InwardDraft.id == draftId))
        return rowCount(result)

    async def staleDrafts(self, stale: StaleDrafts) -> Sequence[InwardDraft]:
        statement = (
            select(InwardDraft)
            .where(
                or_(
                    and_(
                        InwardDraft.status == DraftStatus.READING,
                        InwardDraft.updatedAt < stale.readingBefore,
                    ),
                    and_(
                        InwardDraft.status == DraftStatus.READY,
                        InwardDraft.updatedAt < stale.readyBefore,
                    ),
                )
            )
            .order_by(InwardDraft.id)
            .limit(stale.limit)
        )
        return (await self.session.scalars(statement)).all()


class DraftRowRepository(BaseRepository[InwardDraftRow], DraftRowRepositoryInf):
    model = InwardDraftRow

    # Insert the rows, then let go of them so they don't pile up in the session.
    async def addRows(self, rows: Sequence[InwardDraftRow]) -> None:
        self.session.add_all(rows)
        await self.release(rows)

    async def rowBatch(self, query: RowBatchQuery) -> Sequence[InwardDraftRow]:
        statement = (
            select(InwardDraftRow)
            .where(InwardDraftRow.draftId == query.draftId, InwardDraftRow.rowNo > query.afterRowNo)
            .order_by(InwardDraftRow.rowNo)
            .limit(query.limit)
        )
        return (await self.session.scalars(statement)).all()

    # The rows whose roll number has one of these keys (same rule as roll_code_key()).
    async def rowsWithKeys(self, draftId: int, keys: Collection[str]) -> Sequence[InwardDraftRow]:
        statement = (
            select(InwardDraftRow)
            .where(InwardDraftRow.draftId == draftId, InwardDraftRow.rollNoKey.in_(keys))
            .order_by(InwardDraftRow.rowNo)
        )
        return (await self.session.scalars(statement)).all()

    async def getRow(self, draftId: int, rowNo: int) -> InwardDraftRow | None:
        return await self.get((draftId, rowNo))

    async def pageRows(self, query: DraftRowsQuery) -> PageResult[InwardDraftRow]:
        statement = select(InwardDraftRow).where(InwardDraftRow.draftId == query.draftId)
        if query.attentionOnly:
            statement = statement.where(needsAttention())
        return await self.page(statement.order_by(InwardDraftRow.rowNo), query.params)

    async def deleteRow(self, row: InwardDraftRow) -> None:
        await self.session.delete(row)
        await self.session.flush()

    # Write the rows' changes, then let go of them.
    async def saveRows(self, rows: Sequence[InwardDraftRow]) -> None:
        await self.release(rows)

    # Roll number key -> the first row holding it, for keys more than one row
    # holds. keys None looks at every key of the draft.
    # Roll numbers used on more than one row (keys None: every one), with
    # their first two rows.
    async def repeatedRollNumbers(
        self, draftId: int, keys: Collection[str] | None
    ) -> dict[str, RepeatedRows]:
        rowNo = InwardDraftRow.rowNo
        inOrder = func.array_agg(aggregate_order_by(rowNo, rowNo), type_=ARRAY(Integer))
        statement = (
            select(InwardDraftRow.rollNoKey, inOrder[1], inOrder[2])
            .where(InwardDraftRow.draftId == draftId, InwardDraftRow.rollNoKey.is_not(None))
            .group_by(InwardDraftRow.rollNoKey)
            .having(func.count() > 1)
        )
        if keys is not None:
            statement = statement.where(InwardDraftRow.rollNoKey.in_(keys))
        rows = await self.session.execute(statement)
        return {
            key: RepeatedRows(first=first, second=second)
            for key, first, second in rows
            if key is not None
        }

    async def counts(self, draftId: int) -> DraftCounts:
        row = InwardDraftRow
        millWeightValid = and_(
            row.millWeightKg.is_not(None),
            ~row.problems.contains([{"field": MILL_WEIGHT_FIELD}]),
        )
        statement = select(
            func.count(),
            func.count().filter(row.problems != NO_NOTES),
            func.count().filter(row.warnings != NO_NOTES),
            func.count().filter(needsAttention()),
            func.count().filter(row.scaleWeightKg.is_(None)),
            func.coalesce(
                func.sum(cast(row.millWeightKg, WEIGHT_TOTAL)).filter(millWeightValid),
                cast(literal(0), WEIGHT_TOTAL),
            ),
        ).where(row.draftId == draftId)
        total, problems, warnings, attention, unweighed, millKg = (
            await self.session.execute(statement)
        ).one()
        return DraftCounts(
            rowCount=total,
            problemRows=problems,
            warningRows=warnings,
            attentionRows=attention,
            unweighedRows=unweighed,
            totalMillWeightKg=Decimal(millKg),
        )

    async def release(self, rows: Sequence[InwardDraftRow]) -> None:
        await self.session.flush()
        for row in rows:
            self.session.expunge(row)


def withSupplier() -> Select[InwardDraft, str]:
    return select(InwardDraft, Supplier.name).join(Supplier, Supplier.id == InwardDraft.supplierId)


def needsAttention() -> ColumnElement[bool]:
    return or_(InwardDraftRow.problems != NO_NOTES, InwardDraftRow.warnings != NO_NOTES)
