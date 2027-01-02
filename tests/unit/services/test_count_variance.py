# What closing a stock check finds, from the first scan of each roll and the
# rolls the count expected: each rule of service_count_variance on its own.

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.repositories.repo_count_lines import FirstRollScan, FirstUnknownScan
from app.repositories.repo_counts import ExpectedRoll
from app.services.service_count_variance import CountFindings, varianceOf

AT = datetime(2026, 12, 29, 10, 0, tzinfo=UTC)


# Roll rollId counted in A-01 at AT, available in A-01; facts change any of it.
def scanOf(rollId: int, **facts: Any) -> FirstRollScan:
    base = FirstRollScan(
        lineId=rollId * 10,
        rollId=rollId,
        location="A-01",
        scannedAt=AT,
        status="available",
        rollLocation="A-01",
        dispatchedAt=None,
    )
    return replace(base, **facts)


def resultOf(scan: FirstRollScan, expected: bool = True) -> str:
    stock = [ExpectedRoll(scan.rollId, scan.rollLocation, scan.status)] if expected else []
    rows = varianceOf(CountFindings(countId=1, expected=stock, scans=[scan], unknown=[]))
    return rows[0].result


@pytest.mark.parametrize(
    ("facts", "expected", "result"),
    [
        ({}, True, "matched"),
        ({"location": " a-01 "}, True, "matched"),
        ({"location": None}, True, "matched"),
        ({"location": "B-04"}, True, "wrong_location"),
        ({"rollLocation": None}, True, "wrong_location"),
        ({"location": "B-04"}, False, "wrong_location"),
        ({}, False, "unexpected"),
        ({"status": "written_off"}, False, "unexpected"),
        ({"status": "missing"}, False, "unexpected"),
        (
            {"status": "dispatched", "dispatchedAt": AT + timedelta(minutes=5)},
            False,
            "left_during_count",
        ),
        ({"status": "dispatched", "dispatchedAt": AT - timedelta(days=2)}, False, "unexpected"),
    ],
)
def testEachScannedRollGetsItsResult(facts: dict[str, Any], expected: bool, result: str) -> None:
    assert resultOf(scanOf(7, **facts), expected) == result


def testExpectedRollsNotScannedAreMissingAndUnknownCodesUnexpected() -> None:
    findings = CountFindings(
        countId=3,
        expected=[ExpectedRoll(1, "A-01", "available"), ExpectedRoll(2, "A-02", "on_hold")],
        scans=[scanOf(1)],
        unknown=[FirstUnknownScan(lineId=99, codeKey="XYZ-1", location="A-03")],
    )
    rows = {row.rollId or row.codeKey: row for row in varianceOf(findings)}
    assert {key: row.result for key, row in rows.items()} == {
        1: "matched",
        2: "missing",
        "XYZ-1": "unexpected",
    }
    missing = rows[2]
    assert (missing.statusAtClose, missing.expectedLocation, missing.firstScanId) == (
        "on_hold",
        "A-02",
        None,
    )
    assert (rows["XYZ-1"].scannedLocation, rows["XYZ-1"].firstScanId) == ("A-03", 99)
