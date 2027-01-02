# Matching a supplier's packing list with the rolls received: pure logic, no
# database. Per roll, a line and a roll match on the supplier's roll number
# (spaces, dots, slashes and dashes ignored, as roll_match_key does); per
# spec, rolls and kg are summed on each side. Weights are compared on the
# list's basis (net or gross), within the film's tolerance. When a roll's
# weight can't be put on the list's basis (no core weight to add or take off),
# its weight isn't compared, so no false difference is shown.

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.constants.const_reconciliation import (
    RECON_PERCENT_PLACES,
    ReconLevel,
    ReconResult,
)
from app.constants.const_rolls import WeightBasis
from app.pkg.utils.numbers import plainDecimal

MATCH_KEY_DROPPED = re.compile(r"[\s./-]")
WEIGHT_SCALE = "scale"
WEIGHT_MILL = "mill"
WEIGHT_MIXED = "mixed"


# A line of the list as read: one roll (rolls = 1) or one spec's total.
@dataclass(frozen=True)
class ListLine:
    lineNo: int
    supplierRollNo: str | None
    film: str
    treatment: str | None
    micron: Decimal
    widthMm: Decimal
    lengthM: Decimal | None
    rolls: int
    weightKg: Decimal


# A received roll as the comparison needs it. supplierNo: the number the
# supplier knows it by.
@dataclass(frozen=True)
class ReceivedRoll:
    id: int
    supplierNo: str | None
    film: str
    treatment: str | None
    micron: Decimal
    widthMm: Decimal
    millKg: Decimal
    millBasis: WeightBasis
    coreKg: Decimal | None
    scaleKg: Decimal | None


# What to compare: the list's lines and basis, the rolls received, and the
# weight tolerance of each film (a film without one uses defaultTolerance).
@dataclass(frozen=True)
class MatchInput:
    lines: Sequence[ListLine]
    basis: WeightBasis
    rolls: Sequence[ReceivedRoll]
    tolerances: Mapping[str, Decimal]
    defaultTolerance: Decimal


# One line of the comparison. lineNo: the list line it is about (None for an
# extra roll or spec); rollId: the roll (None when missing, or per spec);
# weightCompared: False when the weights couldn't be compared.
@dataclass(frozen=True)
class ReconFinding:
    level: ReconLevel
    result: ReconResult
    lineNo: int | None
    rollId: int | None
    film: str
    treatment: str | None
    micron: Decimal
    widthMm: Decimal
    expectedRolls: int
    receivedRolls: int
    expectedKg: Decimal | None
    receivedKg: Decimal | None
    weightSource: str | None
    tolerancePct: Decimal | None
    specDiff: dict[str, list[str | None]] | None
    weightCompared: bool = True


type SpecKey = tuple[str, str | None, Decimal, Decimal]


# Spaces, dots, slashes and dashes don't count; case doesn't either.
def matchKey(text: str | None) -> str | None:
    if text is None:
        return None
    key = MATCH_KEY_DROPPED.sub("", text).upper()
    return key or None


# Per roll when every line names its roll, else per spec.
def isPerRoll(lines: Sequence[ListLine]) -> bool:
    return bool(lines) and all(matchKey(line.supplierRollNo) for line in lines)


def matchLines(source: MatchInput) -> list[ReconFinding]:
    if isPerRoll(source.lines):
        return matchPerRoll(source)
    return matchPerSpec(source)


def matchPerRoll(source: MatchInput) -> list[ReconFinding]:
    rollsByKey = {matchKey(roll.supplierNo): roll for roll in source.rolls if roll.supplierNo}
    findings = []
    matchedIds: set[int] = set()
    for line in source.lines:
        roll = rollsByKey.get(matchKey(line.supplierRollNo))
        if roll is None:
            findings.append(missingRoll(line))
            continue
        matchedIds.add(roll.id)
        findings.append(compareRoll(source, line, roll))
    extras = [roll for roll in source.rolls if roll.id not in matchedIds]
    findings += [extraRoll(source, roll) for roll in extras]
    return findings


def missingRoll(line: ListLine) -> ReconFinding:
    return ReconFinding(
        level=ReconLevel.ROLL,
        result=ReconResult.MISSING,
        lineNo=line.lineNo,
        rollId=None,
        film=line.film,
        treatment=line.treatment,
        micron=line.micron,
        widthMm=line.widthMm,
        expectedRolls=1,
        receivedRolls=0,
        expectedKg=line.weightKg,
        receivedKg=None,
        weightSource=None,
        tolerancePct=None,
        specDiff=None,
    )


def extraRoll(source: MatchInput, roll: ReceivedRoll) -> ReconFinding:
    return ReconFinding(
        level=ReconLevel.ROLL,
        result=ReconResult.EXTRA,
        lineNo=None,
        rollId=roll.id,
        film=roll.film,
        treatment=roll.treatment,
        micron=roll.micron,
        widthMm=roll.widthMm,
        expectedRolls=0,
        receivedRolls=1,
        expectedKg=None,
        receivedKg=receivedKgOf(roll, source.basis),
        weightSource=weightSourceOf([roll]),
        tolerancePct=None,
        specDiff=None,
    )


# A different spec first; else the weight within the film's tolerance.
def compareRoll(source: MatchInput, line: ListLine, roll: ReceivedRoll) -> ReconFinding:
    tolerance = source.tolerances.get(roll.film, source.defaultTolerance)
    received = receivedKgOf(roll, source.basis)
    difference = specDiffOf(line, roll)
    compared = weightKnown(roll, source.basis)
    if difference:
        result = ReconResult.SPEC_MISMATCH
    elif compared and beyond(received, line.weightKg, tolerance):
        result = ReconResult.WEIGHT_MISMATCH
    else:
        result = ReconResult.MATCHED
    return ReconFinding(
        level=ReconLevel.ROLL,
        result=result,
        lineNo=line.lineNo,
        rollId=roll.id,
        film=line.film,
        treatment=line.treatment,
        micron=line.micron,
        widthMm=line.widthMm,
        expectedRolls=1,
        receivedRolls=1,
        expectedKg=line.weightKg,
        receivedKg=received,
        weightSource=weightSourceOf([roll]),
        tolerancePct=tolerance,
        specDiff=difference or None,
        weightCompared=compared,
    )


# The spec fields that differ: list value, received value. A list without a
# treatment doesn't check it.
def specDiffOf(line: ListLine, roll: ReceivedRoll) -> dict[str, list[str | None]]:
    pairs: dict[str, tuple[Any, Any]] = {
        "film": (line.film, roll.film),
        "micron": (line.micron, roll.micron),
        "widthMm": (line.widthMm, roll.widthMm),
    }
    if line.treatment is not None:
        pairs["treatment"] = (line.treatment, roll.treatment)
    return {
        name: [textOf(listed), textOf(received)]
        for name, (listed, received) in pairs.items()
        if listed != received
    }


def matchPerSpec(source: MatchInput) -> list[ReconFinding]:
    withTreatment = any(line.treatment is not None for line in source.lines)
    keyOf = specKeyMaker(withTreatment)
    listed: dict[SpecKey, list[ListLine]] = {}
    for line in source.lines:
        listed.setdefault(keyOf(line), []).append(line)
    received: dict[SpecKey, list[ReceivedRoll]] = {}
    for roll in source.rolls:
        received.setdefault(keyOf(roll), []).append(roll)
    return [
        compareSpec(source, key, SpecSides(listed.get(key, []), received.get(key, [])))
        for key in sorted(listed.keys() | received.keys(), key=sortKeyOf)
    ]


# The lines and rolls of one spec.
@dataclass(frozen=True)
class SpecSides:
    lines: list[ListLine]
    rolls: list[ReceivedRoll]


def compareSpec(source: MatchInput, key: SpecKey, sides: SpecSides) -> ReconFinding:
    film, treatment, micron, widthMm = key
    tolerance = source.tolerances.get(film, source.defaultTolerance)
    expectedRolls = sum(line.rolls for line in sides.lines)
    expectedKg = sum((line.weightKg for line in sides.lines), Decimal(0))
    receivedKg = sum((receivedKgOf(roll, source.basis) for roll in sides.rolls), Decimal(0))
    receivedRolls = len(sides.rolls)
    compared = all(weightKnown(roll, source.basis) for roll in sides.rolls)
    if receivedRolls < expectedRolls:
        result = ReconResult.MISSING
    elif receivedRolls > expectedRolls:
        result = ReconResult.EXTRA
    elif compared and beyond(receivedKg, expectedKg, tolerance):
        result = ReconResult.WEIGHT_MISMATCH
    else:
        result = ReconResult.MATCHED
    return ReconFinding(
        level=ReconLevel.SPEC,
        result=result,
        lineNo=sides.lines[0].lineNo if sides.lines else None,
        rollId=None,
        film=film,
        treatment=treatment,
        micron=micron,
        widthMm=widthMm,
        expectedRolls=expectedRolls,
        receivedRolls=receivedRolls,
        expectedKg=expectedKg,
        receivedKg=receivedKg,
        weightSource=weightSourceOf(sides.rolls) if sides.rolls else None,
        tolerancePct=tolerance,
        specDiff=None,
        weightCompared=compared,
    )


def specKeyMaker(withTreatment: bool) -> Callable[[ListLine | ReceivedRoll], SpecKey]:
    def keyOf(item: ListLine | ReceivedRoll) -> SpecKey:
        treatment = item.treatment if withTreatment else None
        return (item.film, treatment, item.micron, item.widthMm)

    return keyOf


def sortKeyOf(key: SpecKey) -> tuple[str, str, Decimal, Decimal]:
    film, treatment, micron, widthMm = key
    return (film, treatment or "", micron, widthMm)


# The roll's weight on the list's basis: the scale's (gross) when it was
# weighed, else the mill's; the core is added or taken off to change basis
# (no core given counts as 0, and weightKnown says the weight isn't compared).
def receivedKgOf(roll: ReceivedRoll, basis: WeightBasis) -> Decimal:
    core = roll.coreKg or Decimal(0)
    if roll.scaleKg is not None:
        gross = roll.scaleKg
    elif roll.millBasis == WeightBasis.GROSS:
        gross = roll.millKg
    else:
        net = roll.millKg
        return net if basis == WeightBasis.NET else net + core
    return gross if basis == WeightBasis.GROSS else gross - core


# Whether the roll's weight can be put on the list's basis: changing between
# net and gross needs the core weight.
def weightKnown(roll: ReceivedRoll, basis: WeightBasis) -> bool:
    rollBasis = WeightBasis.GROSS if roll.scaleKg is not None else roll.millBasis
    return rollBasis == basis or roll.coreKg is not None


def weightSourceOf(rolls: Sequence[ReceivedRoll]) -> str:
    weighed = sum(1 for roll in rolls if roll.scaleKg is not None)
    if weighed == 0:
        return WEIGHT_MILL
    return WEIGHT_SCALE if weighed == len(rolls) else WEIGHT_MIXED


# Off by more than the tolerance, as a percentage of what was listed.
def beyond(received: Decimal, listed: Decimal, tolerancePct: Decimal) -> bool:
    if listed <= 0:
        return received > 0
    return abs(percentOf(received - listed, listed)) > tolerancePct


def percentOf(part: Decimal, whole: Decimal) -> Decimal:
    exponent = Decimal(1).scaleb(-RECON_PERCENT_PLACES)
    return (part * 100 / whole).quantize(exponent, rounding=ROUND_HALF_UP)


def textOf(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return plainDecimal(value)
    return str(value)
