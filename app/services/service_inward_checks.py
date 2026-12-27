# The rules each row of a delivery is checked against, before Confirm and
# whenever it changes: every value read and tidied (numbers rounded, film and
# treatment names matched to the master lists), required values present, roll
# numbers neither repeated in the file nor already in stock, weighing done when
# the warehouse weighs on arrival, and weights that look wrong flagged as
# warnings. Pure logic: what the rules need is loaded by the caller.

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from app.constants.const_inward import (
    CORE_WEIGHT_FIELD,
    DIRECTION_ABOVE,
    DIRECTION_BELOW,
    FILM_FIELD,
    FILM_KG_DIVISOR,
    INWARD_FIELDS,
    LENGTH_FIELD,
    MICRON_FIELD,
    MILL_WEIGHT_FIELD,
    PROBLEM_NOT_WEIGHED,
    PROBLEM_ROLL_RECEIVED,
    PROBLEM_ROLL_REPEATED,
    ROLL_NO_FIELD,
    SCALE_WEIGHT_FIELD,
    WARNING_SCALE_WEIGHT,
    WARNING_SIZE_WEIGHT,
    WIDTH_FIELD,
)
from app.constants.const_rolls import RollNumberMode, WeightBasis
from app.pkg.utils.numbers import plainDecimal
from app.services.service_roll_fields import (
    FieldReader,
    FieldReading,
    FieldRules,
    MasterCatalogs,
    ScaleFacts,
    masterKey,
    percentOff,
    scaleDifference,
)

# A row's values by field key, as text (None for empty).
type RowValues = dict[str, str | None]


# Everything the checks depend on besides the row itself, read once per check run.
@dataclass(frozen=True)
class CheckRules:
    mode: RollNumberMode
    basis: WeightBasis
    weighOnReceipt: bool
    # warn when the scale weight is further than this % from the mill weight
    scaleWarnPct: Decimal
    # warn when the mill weight is further than this % from what the size suggests
    sizeTolerancePct: Decimal
    catalogs: MasterCatalogs


# What other rows and the stock say about this row's roll number.
@dataclass(frozen=True)
class RowStanding:
    # another row of the file with the same roll number (every copy is flagged:
    # the first points at the second, the others at the first)
    repeatOf: int | None = None
    # the inward that already received this roll number
    receivedIn: str | None = None


# A note against one value: a problem (blocks Confirm) or a warning.
@dataclass(frozen=True)
class CellNote:
    field: str
    message: str


@dataclass(frozen=True)
class CheckedRow:
    values: RowValues
    problems: tuple[CellNote, ...]
    warnings: tuple[CellNote, ...]


class DraftRowChecker:
    def __init__(self, rules: CheckRules) -> None:
        self.rules = rules
        self.reader = FieldReader(
            FieldRules(mode=rules.mode, catalogs=rules.catalogs, readsDitto=True)
        )

    # The row tidied, with its problems and warnings.
    def check(self, values: Mapping[str, str | None], standing: RowStanding) -> CheckedRow:
        readings = {
            rule.key: self.reader.readField(rule, values.get(rule.key)) for rule in INWARD_FIELDS
        }
        problems = [
            CellNote(key, reading.problem)
            for key, reading in readings.items()
            if reading.problem is not None
        ]
        problems.extend(self.rowProblems(readings, standing))
        return CheckedRow(
            values={key: reading.value for key, reading in readings.items()},
            problems=tuple(problems),
            warnings=self.weightWarnings(readings),
        )

    # Problems that need more than one value: the roll number against the file
    # and the stock, and the scale weight when every roll must be weighed.
    def rowProblems(
        self, readings: Mapping[str, FieldReading], standing: RowStanding
    ) -> list[CellNote]:
        problems: list[CellNote] = []
        rollNo = readings[ROLL_NO_FIELD]
        if rollNo.value is not None and rollNo.problem is None:
            if standing.repeatOf is not None:
                message = PROBLEM_ROLL_REPEATED.format(rowNo=standing.repeatOf)
                problems.append(CellNote(ROLL_NO_FIELD, message))
            elif standing.receivedIn is not None:
                message = PROBLEM_ROLL_RECEIVED.format(inwardNo=standing.receivedIn)
                problems.append(CellNote(ROLL_NO_FIELD, message))
        scale = readings[SCALE_WEIGHT_FIELD]
        if self.rules.weighOnReceipt and scale.value is None:
            problems.append(CellNote(SCALE_WEIGHT_FIELD, PROBLEM_NOT_WEIGHED))
        return problems

    def weightWarnings(self, readings: Mapping[str, FieldReading]) -> tuple[CellNote, ...]:
        notes = (self.scaleWarning(readings), self.sizeWarning(readings))
        return tuple(note for note in notes if note is not None)

    # The scale weighs film and core: against a net mill weight the core is
    # added back (none given counts as 0).
    def scaleWarning(self, readings: Mapping[str, FieldReading]) -> CellNote | None:
        mill = numberOf(readings, MILL_WEIGHT_FIELD)
        scale = numberOf(readings, SCALE_WEIGHT_FIELD)
        if mill is None or scale is None:
            return None
        core = numberOf(readings, CORE_WEIGHT_FIELD)
        facts = ScaleFacts(scaleKg=scale, millKg=mill, coreKg=core, basis=self.rules.basis)
        difference = scaleDifference(facts)
        if difference.percent <= self.rules.scaleWarnPct:
            return None
        message = WARNING_SCALE_WEIGHT.format(
            percent=plainDecimal(difference.percent),
            direction=directionOf(scale, difference.expectedKg),
        )
        return CellNote(SCALE_WEIGHT_FIELD, message)

    # The film's weight from its size: micron x width x length x density. Only
    # when the length and the film's density are known, and (for a gross mill
    # weight) the core, to take it off.
    def sizeWarning(self, readings: Mapping[str, FieldReading]) -> CellNote | None:
        filmKg = self.filmWeight(readings)
        expected = self.expectedWeight(readings)
        if filmKg is None or expected is None:
            return None
        percent = percentOff(filmKg, expected)
        if percent <= self.rules.sizeTolerancePct:
            return None
        message = WARNING_SIZE_WEIGHT.format(
            percent=plainDecimal(percent),
            direction=directionOf(filmKg, expected),
            expected=plainDecimal(expected.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        )
        return CellNote(MILL_WEIGHT_FIELD, message)

    def filmWeight(self, readings: Mapping[str, FieldReading]) -> Decimal | None:
        mill = numberOf(readings, MILL_WEIGHT_FIELD)
        if mill is None or self.rules.basis == WeightBasis.NET:
            return mill
        core = numberOf(readings, CORE_WEIGHT_FIELD)
        if core is None or core >= mill:
            return None
        return mill - core

    def expectedWeight(self, readings: Mapping[str, FieldReading]) -> Decimal | None:
        film = readings[FILM_FIELD]
        films = self.rules.catalogs.films
        facts = films.get(masterKey(film.value)) if film.value else None
        sizes = [numberOf(readings, key) for key in (MICRON_FIELD, WIDTH_FIELD, LENGTH_FIELD)]
        if film.problem is not None or facts is None or facts.densityGCm3 is None:
            return None
        micron, width, length = sizes
        if micron is None or width is None or length is None:
            return None
        return micron * width * length * facts.densityGCm3 / FILM_KG_DIVISOR


def numberOf(readings: Mapping[str, FieldReading], key: str) -> Decimal | None:
    reading = readings[key]
    return reading.number if reading.problem is None else None


def directionOf(actual: Decimal, expected: Decimal) -> str:
    return DIRECTION_ABOVE if actual > expected else DIRECTION_BELOW
