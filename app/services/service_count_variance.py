# What a stock count found, worked out when it closes, one row per roll (or
# unknown code), from the first scan of each and the rolls in stock the count
# expected:
#   expected and scanned      -> matched, or wrong_location (counted in another bay)
#   in stock, not expected    -> wrong_location (another bay), else unexpected
#   scanned, then dispatched  -> left_during_count
#   out of stock when scanned -> unexpected (written off, missing, already dispatched)
#   expected, not scanned     -> missing
#   a code RollSync doesn't know -> unexpected

from collections.abc import Sequence
from dataclasses import dataclass

from app.constants.const_counts import CountResult
from app.constants.const_rolls import ROLL_TAB_STATUSES, RollStatus, RollTab
from app.models.model_counts import StockCountResult
from app.repositories.repo_count_lines import FirstRollScan, FirstUnknownScan
from app.repositories.repo_counts import ExpectedRoll
from app.services.service_count_views import sameBay


# What closing a count works from.
@dataclass(frozen=True)
class CountFindings:
    countId: int
    expected: Sequence[ExpectedRoll]
    scans: Sequence[FirstRollScan]
    unknown: Sequence[FirstUnknownScan]


def varianceOf(findings: CountFindings) -> list[StockCountResult]:
    expected = {roll.rollId: roll for roll in findings.expected}
    rows = [
        scannedRowOf(findings.countId, scan, scan.rollId in expected) for scan in findings.scans
    ]
    scanned = {scan.rollId for scan in findings.scans}
    rows.extend(
        StockCountResult(
            countId=findings.countId,
            rollId=roll.rollId,
            result=CountResult.MISSING,
            statusAtClose=roll.status,
            expectedLocation=roll.locationCode,
        )
        for roll in findings.expected
        if roll.rollId not in scanned
    )
    rows.extend(
        StockCountResult(
            countId=findings.countId,
            codeKey=scan.codeKey,
            result=CountResult.UNEXPECTED,
            scannedLocation=scan.location,
            firstScanId=scan.lineId,
        )
        for scan in findings.unknown
    )
    return rows


def scannedRowOf(countId: int, scan: FirstRollScan, isExpected: bool) -> StockCountResult:
    return StockCountResult(
        countId=countId,
        rollId=scan.rollId,
        result=resultOf(scan, isExpected),
        statusAtClose=scan.status,
        expectedLocation=scan.rollLocation,
        scannedLocation=scan.location,
        firstScanId=scan.lineId,
    )


def resultOf(scan: FirstRollScan, isExpected: bool) -> CountResult:
    if scan.status in ROLL_TAB_STATUSES[RollTab.IN_STOCK]:
        if countedElsewhere(scan):
            return CountResult.WRONG_LOCATION
        return CountResult.MATCHED if isExpected else CountResult.UNEXPECTED
    leftAfter = scan.dispatchedAt is not None and scan.dispatchedAt > scan.scannedAt
    if scan.status == RollStatus.DISPATCHED and leftAfter:
        return CountResult.LEFT_DURING_COUNT
    return CountResult.UNEXPECTED


# Counted in a bay other than the one RollSync has (a roll with no bay counts
# as elsewhere once a bay was given).
def countedElsewhere(scan: FirstRollScan) -> bool:
    if scan.location is None:
        return False
    return scan.rollLocation is None or not sameBay(scan.rollLocation, scan.location)
