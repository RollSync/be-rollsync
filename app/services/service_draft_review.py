# Re-checking a draft's rows against the rules, shared by every action that can
# change what a row's notes should say: reading the file, a fixed value, a
# deleted row, new delivery details, and Confirm (which re-checks everything in
# its own transaction, so it never trusts notes saved earlier). Rows are
# checked a batch at a time and let go of after saving.

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, tzinfo
from decimal import Decimal

from app.constants.const_inward import (
    DATE_IN_FUTURE,
    INWARD_FIELDS,
    SUPPLIER_INACTIVE,
)
from app.constants.const_rolls import RollNumberMode, WeightBasis
from app.constants.const_settings import (
    SETTING_RECEIPT_WEIGHT_WARN_PCT,
    SETTING_ROLL_NUMBER_MODE,
    SETTING_ROLL_NUMBER_PREFIX,
    SETTING_WEIGH_ON_RECEIPT,
    SETTING_WEIGHT_CHECK_TOLERANCE_PCT,
)
from app.core.errors.domain import FieldProblem, ValidationError
from app.models.model_inwards import InwardDraft, InwardDraftRow
from app.pkg.utils.time import todayIn
from app.repositories.repo_inward_drafts import (
    DraftRowRepositoryInf,
    RepeatedRows,
    RowBatchQuery,
)
from app.repositories.repo_inward_rolls import InwardRollRepositoryInf, ReceivedLookup
from app.schemas.schema_inwards import InwardDetailsIn
from app.schemas.schema_masters import FilmOut, SupplierOut, TreatmentOut
from app.services.service_inward_checks import (
    CellNote,
    CheckedRow,
    CheckRules,
    DraftRowChecker,
    RowStanding,
)
from app.services.service_masters import MasterServiceInf, NamedServiceInf
from app.services.service_roll_fields import loadCatalogs
from app.services.service_settings import SettingsServiceInf

# The delivery dates that can't be in the future.
DATE_FIELDS = ("supplierInvoiceDate", "receivedOn")
SUPPLIER_FIELD = "supplierId"


# Delivery details to check: the supplier (None leaves it unchecked) and the
# dates by field.
@dataclass(frozen=True)
class DetailCheck:
    supplierId: int | None
    dates: Mapping[str, date]

    @classmethod
    def ofDetails(cls, details: InwardDetailsIn) -> "DetailCheck":
        dates = {field: getattr(details, field) for field in DATE_FIELDS}
        return cls(supplierId=details.supplierId, dates=dates)


# The run-time settings receiving depends on (Settings screen).
@dataclass(frozen=True)
class ReceivingSettings:
    mode: RollNumberMode
    prefix: str
    weighOnReceipt: bool
    scaleWarnPct: Decimal
    sizeTolerancePct: Decimal


@dataclass(frozen=True)
class DraftReviewDependencies:
    rows: DraftRowRepositoryInf
    rolls: InwardRollRepositoryInf
    settings: SettingsServiceInf
    suppliers: MasterServiceInf[int, SupplierOut]
    films: NamedServiceInf[FilmOut]
    treatments: NamedServiceInf[TreatmentOut]
    # rows checked and held in memory at once (IMPORT_BATCH_ROWS)
    batchRows: int
    # the business's timezone (TIMEZONE), for "not in the future"
    zone: tzinfo


# Rows to check together, with the checker and the draft's repeated roll
# numbers (key -> the first row holding it).
@dataclass(frozen=True)
class RecheckBatch:
    checker: DraftRowChecker
    draft: InwardDraft
    rows: Sequence[InwardDraftRow]
    repeats: Mapping[str, RepeatedRows]


# What is known about roll numbers: repeated in the file (key -> first row),
# and already in stock (key -> inward number).
@dataclass(frozen=True)
class RollNumberFacts:
    repeats: Mapping[str, RepeatedRows]
    received: Mapping[str, str]


class DraftReviewInf(ABC):
    @abstractmethod
    async def receivingSettings(self) -> ReceivingSettings: ...

    @abstractmethod
    async def activeSupplier(self, supplierId: int) -> SupplierOut: ...

    @abstractmethod
    async def checkDetails(self, check: DetailCheck) -> None: ...

    @abstractmethod
    async def recheckAll(self, draft: InwardDraft) -> None: ...

    @abstractmethod
    async def recheckRows(self, draft: InwardDraft, rows: Sequence[InwardDraftRow]) -> None: ...


class DraftReview(DraftReviewInf):
    def __init__(self, deps: DraftReviewDependencies) -> None:
        self.rows = deps.rows
        self.rolls = deps.rolls
        self.settings = deps.settings
        self.suppliers = deps.suppliers
        self.films = deps.films
        self.treatments = deps.treatments
        self.batchRows = deps.batchRows
        self.zone = deps.zone

    async def receivingSettings(self) -> ReceivingSettings:
        return ReceivingSettings(
            mode=RollNumberMode(await self.settings.getText(SETTING_ROLL_NUMBER_MODE)),
            prefix=await self.settings.getText(SETTING_ROLL_NUMBER_PREFIX),
            weighOnReceipt=await self.settings.getBool(SETTING_WEIGH_ON_RECEIPT),
            scaleWarnPct=await self.settings.getNumber(SETTING_RECEIPT_WEIGHT_WARN_PCT),
            sizeTolerancePct=await self.settings.getNumber(SETTING_WEIGHT_CHECK_TOLERANCE_PCT),
        )

    # The supplier, which must exist and still be active. Raises
    # ResourceNotFound and ValidationError (inactive).
    async def activeSupplier(self, supplierId: int) -> SupplierOut:
        supplier = await self.suppliers.getRow(supplierId)
        if not supplier.isActive:
            raise ValidationError.ofField(SUPPLIER_FIELD, SUPPLIER_INACTIVE)
        return supplier

    # Delivery details: an active supplier, and dates not in the future (in
    # the business's timezone). Raises ResourceNotFound, and ValidationError
    # naming every bad field.
    async def checkDetails(self, check: DetailCheck) -> None:
        problems: list[FieldProblem] = []
        if check.supplierId is not None:
            supplier = await self.suppliers.getRow(check.supplierId)
            if not supplier.isActive:
                problems.append(FieldProblem(SUPPLIER_FIELD, SUPPLIER_INACTIVE))
        today = todayIn(self.zone)
        problems += [
            FieldProblem(field, DATE_IN_FUTURE)
            for field, value in check.dates.items()
            if value > today
        ]
        if problems:
            raise ValidationError.ofFields(problems)

    # Every row of the draft, in row order, a batch at a time.
    async def recheckAll(self, draft: InwardDraft) -> None:
        checker = await self.checkerFor(draft)
        repeats = await self.rows.repeatedRollNumbers(draft.id, None)
        afterRowNo = 0
        while batch := await self.rows.rowBatch(
            RowBatchQuery(draftId=draft.id, afterRowNo=afterRowNo, limit=self.batchRows)
        ):
            afterRowNo = batch[-1].rowNo
            await self.recheck(RecheckBatch(checker, draft, batch, repeats))

    # These rows only (a fix touches its own row and the rows sharing its old
    # or new roll number).
    async def recheckRows(self, draft: InwardDraft, rows: Sequence[InwardDraftRow]) -> None:
        keys = {row.rollNoKey for row in rows if row.rollNoKey}
        repeats = await self.rows.repeatedRollNumbers(draft.id, keys)
        await self.recheck(RecheckBatch(await self.checkerFor(draft), draft, rows, repeats))

    # Check the batch's rows (their roll numbers looked up in stock together)
    # and save them.
    async def recheck(self, batch: RecheckBatch) -> None:
        lookup = ReceivedLookup(
            supplierId=batch.draft.supplierId,
            mode=batch.checker.rules.mode,
            keys={row.rollNoKey for row in batch.rows if row.rollNoKey},
        )
        facts = RollNumberFacts(
            repeats=batch.repeats, received=await self.rolls.receivedRollNumbers(lookup)
        )
        for row in batch.rows:
            applyCheck(row, batch.checker.check(valuesOf(row), standingOf(row, facts)))
        await self.rows.saveRows(batch.rows)

    async def checkerFor(self, draft: InwardDraft) -> DraftRowChecker:
        receiving = await self.receivingSettings()
        rules = CheckRules(
            mode=receiving.mode,
            basis=WeightBasis(draft.millWeightBasis),
            weighOnReceipt=receiving.weighOnReceipt,
            scaleWarnPct=receiving.scaleWarnPct,
            sizeTolerancePct=receiving.sizeTolerancePct,
            catalogs=await loadCatalogs(self.films, self.treatments),
        )
        return DraftRowChecker(rules)


def standingOf(row: InwardDraftRow, facts: RollNumberFacts) -> RowStanding:
    if not row.rollNoKey:
        return RowStanding()
    repeated = facts.repeats.get(row.rollNoKey)
    return RowStanding(
        repeatOf=repeated.otherThan(row.rowNo) if repeated else None,
        receivedIn=facts.received.get(row.rollNoKey),
    )


def valuesOf(row: InwardDraftRow) -> dict[str, str | None]:
    return {rule.key: getattr(row, rule.key) for rule in INWARD_FIELDS}


# Write the tidied values and the notes onto the row.
def applyCheck(row: InwardDraftRow, checked: CheckedRow) -> None:
    for key, value in checked.values.items():
        setattr(row, key, value)
    row.problems = notesOf(checked.problems)
    row.warnings = notesOf(checked.warnings)


def notesOf(notes: Sequence[CellNote]) -> list[dict[str, str]]:
    return [{"field": note.field, "message": note.message} for note in notes]
