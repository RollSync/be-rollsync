# How stock counts read on the screens, the phone and the workbook: a count's
# scope and its words, what the caller may do, a list row, a variance row
# with the fixes it may take, and a scan as the counter sees it.

from app.constants.const_counts import (
    COUNT_DECISION_CHOICES,
    COUNT_DECISION_LABELS,
    COUNT_ELSEWHERE_NOTE,
    COUNT_RESTORABLE_STATUSES,
    COUNT_RESULT_LABELS,
    COUNT_SCAN_MESSAGES,
    COUNT_SCOPE_ALL,
    COUNT_SCOPE_LOCATION,
    COUNT_SCOPE_RECOUNT,
    COUNT_SCOPE_SEPARATOR,
    COUNT_STATUS_NOTE,
    CountDecision,
    CountResult,
    CountScanKind,
    CountStatus,
)
from app.constants.const_rolls import ROLL_STATUS_LABELS, ROLL_TAB_STATUSES, RollStatus, RollTab
from app.core.auth import AuthContext
from app.core.permissions import Permission
from app.models.model_counts import StockCount, StockCountResult
from app.pkg.excel.xlsx_writer import CellValue
from app.repositories.repo_count_lines import CountLineRow
from app.repositories.repo_count_results import ResultRow
from app.repositories.repo_counts import CountListRow, CountScopeKey
from app.schemas.schema_common import NamedRefOut, PersonOut
from app.schemas.schema_counts import (
    CountActionsOut,
    CountDispatchOut,
    CountHoldOut,
    CountListItemOut,
    CountRefOut,
    CountResultOut,
    CountScanOut,
    CountScopeOut,
)
from app.services.service_roll_history import personOf
from app.services.service_spec_text import specText


def scopeKeyOf(count: StockCount) -> CountScopeKey:
    return CountScopeKey(
        location=count.scopeLocation,
        film=count.scopeFilm,
        treatment=count.scopeTreatment,
        micron=count.scopeMicron,
        widthMm=count.scopeWidthMm,
        targetsOf=count.id if count.recountOfId is not None else None,
    )


def scopeOf(count: StockCount, recountOfNo: str | None) -> CountScopeOut:
    return CountScopeOut(
        location=count.scopeLocation,
        film=count.scopeFilm,
        treatment=count.scopeTreatment,
        micron=count.scopeMicron,
        widthMm=count.scopeWidthMm,
        text=scopeTextOf(count, recountOfNo),
    )


# "Bay A · BOPP Gloss · 20 mic", "Whole warehouse", "Recount of SC-000004".
def scopeTextOf(count: StockCount, recountOfNo: str | None) -> str:
    if recountOfNo is not None:
        return COUNT_SCOPE_RECOUNT.format(countNo=recountOfNo)
    bay = COUNT_SCOPE_LOCATION.format(location=count.scopeLocation) if count.scopeLocation else ""
    spec = specText(count.scopeFilm, count.scopeTreatment, count.scopeMicron, count.scopeWidthMm)
    return COUNT_SCOPE_SEPARATOR.join(part for part in (bay, spec) if part) or COUNT_SCOPE_ALL


def refOf(countId: int | None, countNo: str | None) -> CountRefOut | None:
    if countId is None or countNo is None:
        return None
    return CountRefOut(id=countId, countNo=countNo)


def actionsOf(count: StockCount, context: AuthContext) -> CountActionsOut:
    counts = context.can(Permission.SCAN_COUNTS)
    manages = context.can(Permission.MANAGE_COUNTS)
    isOpen = count.status == CountStatus.OPEN
    closed = count.status == CountStatus.CLOSED
    return CountActionsOut(
        scan=counts and isOpen,
        close=counts and isOpen,
        approve=manages and closed,
        recount=manages and closed,
        cancel=manages and (isOpen or closed),
    )


def listItemOf(row: CountListRow) -> CountListItemOut:
    count = row.count
    return CountListItemOut(
        id=count.id,
        countNo=count.countNo,
        status=CountStatus(count.status),
        scope=scopeOf(count, row.recountOfNo),
        isBlind=count.isBlind,
        recountOf=refOf(count.recountOfId, row.recountOfNo),
        startedBy=PersonOut(id=count.startedBy, fullName=row.startedByName),
        startedAt=count.startedAt,
        closedAt=count.closedAt,
        scanned=row.scanned,
        differences=row.differences,
    )


# The fixes a row may take, the suggested one first. An unexpected roll can
# be restored only from written off or missing.
def choicesOf(result: StockCountResult) -> tuple[CountDecision, ...]:
    kind = CountResult(result.result)
    if kind == CountResult.UNEXPECTED and result.statusAtClose not in COUNT_RESTORABLE_STATUSES:
        return (CountDecision.NO_CHANGE,)
    return COUNT_DECISION_CHOICES[kind]


def resultOf(row: ResultRow) -> CountResultOut:
    result, roll, hold, dispatch = row.result, row.roll, row.hold, row.dispatch
    return CountResultOut(
        id=result.id,
        rollId=result.rollId,
        rollNo=roll.rollNo if roll else None,
        code=result.codeKey,
        film=roll.film if roll else None,
        treatment=roll.treatment if roll else None,
        micron=roll.micron if roll else None,
        widthMm=roll.widthMm if roll else None,
        statusAtClose=RollStatus(result.statusAtClose) if result.statusAtClose else None,
        statusNow=RollStatus(roll.status) if roll else None,
        expectedLocation=result.expectedLocation,
        scannedLocation=result.scannedLocation,
        countedBy=personOf(row.countedById, row.countedByName),
        scannedAt=row.scannedAt,
        result=CountResult(result.result),
        hold=CountHoldOut(
            id=hold.holdId,
            holdNo=hold.holdNo,
            customer=NamedRefOut(id=hold.customerId, name=hold.customerName),
        )
        if hold
        else None,
        dispatch=CountDispatchOut(
            id=dispatch.dispatchId, dispatchNo=dispatch.dispatchNo, at=dispatch.at
        )
        if dispatch
        else None,
        choices=list(choicesOf(result)),
        decision=CountDecision(result.decision) if result.decision else None,
        note=result.note,
        decidedBy=personOf(result.decidedBy, row.decidedByName),
        decidedAt=result.decidedAt,
    )


def sheetRowOf(row: ResultRow) -> list[CellValue]:
    result, roll = row.result, row.roll
    status = ROLL_STATUS_LABELS[RollStatus(result.statusAtClose)] if result.statusAtClose else None
    decision = COUNT_DECISION_LABELS[CountDecision(result.decision)] if result.decision else None
    return [
        roll.rollNo if roll else result.codeKey,
        roll.film if roll else None,
        roll.treatment if roll else None,
        roll.micron if roll else None,
        roll.widthMm if roll else None,
        status,
        result.expectedLocation,
        result.scannedLocation,
        row.countedByName,
        COUNT_RESULT_LABELS[CountResult(result.result)],
        decision,
    ]


# A scan as the counter sees it, with where RollSync thinks the roll is when
# that differs (another bay, or out of stock).
def scanOf(row: CountLineRow) -> CountScanOut:
    line, roll = row.line, row.roll
    kind = (
        CountScanKind.UNKNOWN
        if roll is None
        else CountScanKind.REPEAT
        if row.repeat
        else CountScanKind.COUNTED
    )
    note = None
    if roll is not None and kind == CountScanKind.COUNTED:
        if roll.status not in ROLL_TAB_STATUSES[RollTab.IN_STOCK]:
            note = COUNT_STATUS_NOTE.format(status=ROLL_STATUS_LABELS[RollStatus(roll.status)])
        elif (
            roll.locationCode
            and line.locationScanned
            and not sameBay(roll.locationCode, line.locationScanned)
        ):
            note = COUNT_ELSEWHERE_NOTE.format(location=roll.locationCode)
    return CountScanOut(
        id=line.id,
        code=line.rawCode,
        rollId=line.rollId,
        rollNo=roll.rollNo if roll else None,
        kind=kind,
        message=COUNT_SCAN_MESSAGES[kind],
        note=note,
        location=line.locationScanned,
        scannedAt=line.scannedAt,
    )


# Bay codes match with case and outer spaces ignored.
def sameBay(first: str, second: str) -> bool:
    return first.strip().upper() == second.strip().upper()
