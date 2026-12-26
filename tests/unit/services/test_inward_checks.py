# The rules each delivery row is checked against (pure logic, no database).

from collections.abc import Mapping
from dataclasses import replace
from decimal import Decimal

import pytest

from app.constants.const_inward import INWARD_FIELDS
from app.constants.const_rolls import RollNumberMode, WeightBasis
from app.pkg.excel.table_scanner import headerKey
from app.services.service_inward_checks import CellNote, CheckRules, DraftRowChecker, RowStanding
from app.services.service_roll_fields import (
    MasterCatalogs,
    MasterFacts,
    ScaleFacts,
    scaleDifference,
)

RULES = CheckRules(
    mode=RollNumberMode.MILL,
    basis=WeightBasis.NET,
    weighOnReceipt=False,
    scaleWarnPct=Decimal("1.5"),
    sizeTolerancePct=Decimal(3),
    catalogs=MasterCatalogs(
        films={
            "bopp": MasterFacts("BOPP", True, Decimal("0.905")),
            "old film": MasterFacts("Old Film", False, None),
            "pet": MasterFacts("PET", True, None),
        },
        treatments={"corona": MasterFacts("Corona", True), "none": MasterFacts("None", False)},
    ),
)
GOOD: dict[str, str | None] = {
    "rollNo": "S 101",
    "film": "bopp",
    "micron": "20",
    "widthMm": "1000",
    "millWeightKg": "500",
}


def check(
    changes: Mapping[str, str | None],
    rules: CheckRules = RULES,
    standing: RowStanding | None = None,
) -> tuple[dict[str, str | None], list[CellNote], list[CellNote]]:
    checked = DraftRowChecker(rules).check({**GOOD, **changes}, standing or RowStanding())
    return checked.values, list(checked.problems), list(checked.warnings)


def problemsOf(changes: Mapping[str, str | None], rules: CheckRules = RULES) -> list[CellNote]:
    return check(changes, rules)[1]


def testAGoodRowHasNoNotesAndIsTidied() -> None:
    values, problems, warnings = check({"treatment": " CORONA ", "remarks": "  ok "})
    assert (problems, warnings) == ([], [])
    assert values["film"] == "BOPP"
    assert values["treatment"] == "Corona"
    assert values["remarks"] == "ok"
    assert set(values) == {rule.key for rule in INWARD_FIELDS}


@pytest.mark.parametrize(
    ("typed", "stored"),
    [
        ("1,250.456 kg", "1250.46"),
        ("352.4KG", "352.4"),
        ("500.005", "500.01"),
        (".5", "0.5"),
        ("12.", "12"),
        ("20.00", "20"),
    ],
)
def testNumbersAreReadAsPeopleTypeThem(typed: str, stored: str) -> None:
    values, problems, _ = check({"millWeightKg": typed})
    assert problems == []
    assert values["millWeightKg"] == stored


@pytest.mark.parametrize(
    ("field", "typed", "message"),
    [
        ("millWeightKg", "abc", "Enter a number"),
        ("millWeightKg", "1 250", "Enter a number"),
        ("millWeightKg", "-5", "Must be more than 0"),
        ("millWeightKg", "0", "Must be more than 0"),
        ("millWeightKg", "0.004", "Must be more than 0"),
        ("micron", "1000", "Must be less than 1000"),
        ("micron", "999.96", "Must be less than 1000"),
        ("millWeightKg", "9" * 40, "Must be less than 10000000"),
        ("micron", "0." + "0" * 60 + "1", "Must be more than 0"),
        ("rollNo", "X" * 41, "Use at most 40 characters"),
        ("film", "LDPE", "Not in the film list"),
        ("film", "old  FILM", "This film is no longer used"),
        ("treatment", "Plasma", "Not in the treatment list"),
        ("treatment", "none", "This treatment is no longer used"),
        ("film", None, "Fill this in"),
        ("micron", "  ", "Fill this in"),
    ],
)
def testBadValuesGetAProblem(field: str, typed: str | None, message: str) -> None:
    assert problemsOf({field: typed}) == [CellNote(field, message)]


def testABadValueIsKeptAsTyped() -> None:
    values, _, _ = check({"millWeightKg": " abc "})
    assert values["millWeightKg"] == "abc"


def testAnInactiveFilmShowsItsProperName() -> None:
    assert check({"film": "old film"})[0]["film"] == "Old Film"


def testADittoLeftInADittoColumnIsAProblem() -> None:
    assert problemsOf({"film": "-"}) == [
        CellNote("film", 'Type the value: "-" copies only from a filled row above')
    ]


def testADittoInAnotherColumnMeansEmpty() -> None:
    values, problems, _ = check({"remarks": "-", "millWeightKg": "do"})
    assert values["remarks"] is None
    assert problems == [CellNote("millWeightKg", "Fill this in")]


def testTheRollNumberIsOptionalInOwnMode() -> None:
    own = replace(RULES, mode=RollNumberMode.OWN)
    assert problemsOf({"rollNo": None}, own) == []
    assert problemsOf({"rollNo": None}) == [CellNote("rollNo", "Fill this in")]


def testRepeatsAndStockDuplicatesAreFlaggedOnTheRollNumber() -> None:
    repeated = check({}, standing=RowStanding(repeatOf=3, receivedIn="IN-000001"))[1]
    received = check({}, standing=RowStanding(receivedIn="IN-000001"))[1]
    assert repeated == [CellNote("rollNo", "Same roll number as row 3")]
    assert received == [CellNote("rollNo", "Already received in IN-000001")]


def testAnInvalidRollNumberIsNotAlsoCalledADuplicate() -> None:
    problems = check({"rollNo": "X" * 41}, standing=RowStanding(repeatOf=2))[1]
    assert [note.message for note in problems] == ["Use at most 40 characters"]


def testWeighingOnArrivalNeedsAScaleWeight() -> None:
    weigh = replace(RULES, weighOnReceipt=True)
    assert problemsOf({}, weigh) == [CellNote("scaleWeightKg", "Weigh before confirming")]
    assert problemsOf({"scaleWeightKg": "502"}, weigh) == []


@pytest.mark.parametrize(
    ("basis", "core", "scale", "warning"),
    [
        (WeightBasis.NET, None, "507.5", None),
        (WeightBasis.NET, None, "508", "Scale weight is 1.6% above the mill weight"),
        (WeightBasis.NET, "10", "515", None),
        (WeightBasis.NET, "10", "500", "Scale weight is 2% below the mill weight"),
        (WeightBasis.GROSS, "10", "500", None),
        (WeightBasis.GROSS, None, "480", "Scale weight is 4% below the mill weight"),
    ],
)
def testTheScaleWeightIsComparedOnTheSameBasis(
    basis: WeightBasis, core: str | None, scale: str, warning: str | None
) -> None:
    rules = replace(RULES, basis=basis)
    warnings = check({"coreWeightKg": core, "scaleWeightKg": scale}, rules)[2]
    expected = [CellNote("scaleWeightKg", warning)] if warning else []
    assert warnings == expected


def testTheWeightIsComparedWithWhatTheSizeSuggests() -> None:
    sized = {"lengthM": "27624", "millWeightKg": "500"}
    assert check(sized)[2] == []
    heavy = check({**sized, "millWeightKg": "540"})[2]
    assert heavy == [
        CellNote("millWeightKg", "Weight is 8% above what the size suggests (499.99 kg)")
    ]


@pytest.mark.parametrize(
    "changes",
    [
        {"lengthM": None, "millWeightKg": "900"},
        {"lengthM": "27624", "film": "pet", "millWeightKg": "900"},
        {"lengthM": "27624", "film": "LDPE", "millWeightKg": "900"},
        {"lengthM": "abc", "millWeightKg": "900"},
    ],
)
def testTheSizeCheckNeedsALengthAndADensity(changes: dict[str, str | None]) -> None:
    assert [note.field for note in check(changes)[2]] == []


def testAGrossWeightSizeCheckTakesTheCoreOff() -> None:
    gross = replace(RULES, basis=WeightBasis.GROSS)
    sized = {"lengthM": "27624", "millWeightKg": "515", "coreWeightKg": "15"}
    assert check(sized, gross)[2] == []
    assert check({**sized, "coreWeightKg": None}, gross)[2] == []
    assert check({**sized, "coreWeightKg": "600"}, gross)[2] == []


def testEveryHeaderNameMeansOneColumnOnly() -> None:
    seen: dict[str, str] = {}
    for rule in INWARD_FIELDS:
        for name in (rule.label, rule.key, *rule.aliases):
            key = headerKey(name)
            assert seen.setdefault(key, rule.key) == rule.key, name


@pytest.mark.parametrize(
    ("facts", "expected", "difference", "percent"),
    [
        # The scale weighs the core too: against a net mill weight it is added back.
        (ScaleFacts(Decimal(512), Decimal(500), Decimal(10), WeightBasis.NET), 510, 2, "0.4"),
        (ScaleFacts(Decimal(495), Decimal(500), None, WeightBasis.NET), 500, -5, "1.0"),
        # A gross mill weight already holds the core.
        (ScaleFacts(Decimal(512), Decimal(500), Decimal(10), WeightBasis.GROSS), 500, 12, "2.4"),
    ],
)
def testTheScaleWeightIsComparedLikeTheMillWeighed(
    facts: ScaleFacts, expected: int, difference: int, percent: str
) -> None:
    found = scaleDifference(facts)
    assert (found.expectedKg, found.differenceKg) == (Decimal(expected), Decimal(difference))
    assert found.percent == Decimal(percent)
