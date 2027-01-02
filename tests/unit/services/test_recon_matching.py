from dataclasses import replace
from decimal import Decimal

from app.constants.const_reconciliation import ReconLevel, ReconResult
from app.constants.const_rolls import WeightBasis
from app.services.service_recon_matching import (
    ListLine,
    MatchInput,
    ReceivedRoll,
    ReconFinding,
    beyond,
    matchKey,
    matchLines,
    receivedKgOf,
)

LINE = ListLine(
    lineNo=1,
    supplierRollNo="S 1",
    film="BOPP",
    treatment=None,
    micron=Decimal(20),
    widthMm=Decimal(1000),
    lengthM=None,
    rolls=1,
    weightKg=Decimal(500),
)
ROLL = ReceivedRoll(
    id=7,
    supplierNo="S1",
    film="BOPP",
    treatment="Corona",
    micron=Decimal(20),
    widthMm=Decimal(1000),
    millKg=Decimal(500),
    millBasis=WeightBasis.NET,
    coreKg=Decimal(4),
    scaleKg=None,
)


def matched(
    lines: list[ListLine], rolls: list[ReceivedRoll], tolerances: dict[str, Decimal] | None = None
) -> list[ReconFinding]:
    source = MatchInput(
        lines=lines,
        basis=WeightBasis.NET,
        rolls=rolls,
        tolerances=tolerances or {},
        defaultTolerance=Decimal("0.5"),
    )
    return matchLines(source)


def testTheKeyIgnoresSpacesDotsSlashesDashesAndCase() -> None:
    assert matchKey(" s-1/a.b ") == "S1AB"
    assert matchKey(" - ") is None
    assert matchKey(None) is None


def testWeightsArePutOnTheListsBasis() -> None:
    assert receivedKgOf(ROLL, WeightBasis.NET) == Decimal(500)
    assert receivedKgOf(ROLL, WeightBasis.GROSS) == Decimal(504)
    weighed = replace(ROLL, scaleKg=Decimal(506))
    assert receivedKgOf(weighed, WeightBasis.GROSS) == Decimal(506)
    assert receivedKgOf(weighed, WeightBasis.NET) == Decimal(502)


def testTheToleranceIsAPercentageOfWhatWasListed() -> None:
    assert not beyond(Decimal("502.5"), Decimal(500), Decimal("0.5"))
    assert beyond(Decimal("502.6"), Decimal(500), Decimal("0.5"))
    assert beyond(Decimal(1), Decimal(0), Decimal("0.5"))


def testARollMatchesOnItsNumberAndAListWithoutTreatmentDoesntCheckIt() -> None:
    [finding] = matched([LINE], [ROLL])
    assert (finding.level, finding.result, finding.rollId) == (
        ReconLevel.ROLL,
        ReconResult.MATCHED,
        7,
    )


def testADifferentSpecComesBeforeTheWeight() -> None:
    [finding] = matched([replace(LINE, micron=Decimal(25), weightKg=Decimal(400))], [ROLL])
    assert finding.result == ReconResult.SPEC_MISMATCH
    assert finding.specDiff == {"micron": ["25", "20"]}


def testAFilmsOwnToleranceWins() -> None:
    heavier = replace(LINE, weightKg=Decimal(490))
    [strict] = matched([heavier], [ROLL])
    [loose] = matched([heavier], [ROLL], tolerances={"BOPP": Decimal(3)})
    assert (strict.result, loose.result) == (ReconResult.WEIGHT_MISMATCH, ReconResult.MATCHED)


def testPerSpecSumsRollsAndKg() -> None:
    perSpec = replace(LINE, supplierRollNo=None, rolls=2, weightKg=Decimal(1000))
    second = replace(ROLL, id=8, supplierNo="S2")
    [both] = matched([perSpec], [ROLL, second])
    assert (both.level, both.result, both.receivedRolls) == (
        ReconLevel.SPEC,
        ReconResult.MATCHED,
        2,
    )
    [short] = matched([perSpec], [ROLL])
    assert (short.result, short.expectedRolls, short.receivedRolls) == (ReconResult.MISSING, 2, 1)


def testWithoutACoreWeightNetAndGrossArentComparedSoNoFalseDifferenceShows() -> None:
    # The list is net; the roll was weighed on the scale (gross) and has no core weight.
    weighed = replace(ROLL, coreKg=None, scaleKg=Decimal(504))
    [finding] = matched([LINE], [weighed])
    assert (finding.result, finding.weightCompared) == (ReconResult.MATCHED, False)
    # The mill's gross weight, no core: not compared either.
    grossMill = replace(ROLL, coreKg=None, millBasis=WeightBasis.GROSS, millKg=Decimal(504))
    [mill] = matched([LINE], [grossMill])
    assert (mill.result, mill.weightCompared) == (ReconResult.MATCHED, False)


def testTheSameBasisNeedsNoCoreWeight() -> None:
    noCore = replace(ROLL, coreKg=None, millKg=Decimal(480))
    [finding] = matched([LINE], [noCore])
    assert (finding.result, finding.weightCompared) == (ReconResult.WEIGHT_MISMATCH, True)


def testASpecIsComparedOnlyWhenEveryRollsWeightCanBe() -> None:
    perSpec = replace(LINE, supplierRollNo=None, rolls=2, weightKg=Decimal(1000))
    weighed = replace(ROLL, id=8, supplierNo="S2", coreKg=None, scaleKg=Decimal(520))
    [spec] = matched([perSpec], [ROLL, weighed])
    assert (spec.result, spec.weightCompared) == (ReconResult.MATCHED, False)
    [short] = matched([perSpec], [weighed])
    assert short.result == ReconResult.MISSING
