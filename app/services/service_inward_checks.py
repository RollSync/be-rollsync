# The rules each row of a delivery is checked against, before Confirm and
# whenever it changes: every value read and tidied (numbers rounded, film and
# treatment names matched to the master lists), required values present, roll
# numbers neither repeated in the file nor already in stock, weighing done when
# the warehouse weighs on arrival, and weights that look wrong flagged as
# warnings. Pure logic: what the rules need is loaded by the caller.

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from app.constants.const_inward import (
    CORE_WEIGHT_FIELD,
    DIRECTION_ABOVE,
    DIRECTION_BELOW,
    DITTO_MARKS,
    FILM_FIELD,
    FILM_KG_DIVISOR,
    INWARD_FIELDS,
    LENGTH_FIELD,
    MICRON_FIELD,
    MILL_WEIGHT_FIELD,
    NUMBER_PATTERN,
    PERCENT_PLACES,
    PROBLEM_DITTO,
    PROBLEM_INACTIVE_FILM,
    PROBLEM_INACTIVE_TREATMENT,
    PROBLEM_NOT_NUMBER,
    PROBLEM_NOT_POSITIVE,
    PROBLEM_NOT_WEIGHED,
    PROBLEM_REQUIRED,
    PROBLEM_ROLL_RECEIVED,
    PROBLEM_ROLL_REPEATED,
    PROBLEM_TOO_BIG,
    PROBLEM_TOO_LONG,
    PROBLEM_UNKNOWN_FILM,
    PROBLEM_UNKNOWN_TREATMENT,
    ROLL_NO_FIELD,
    SCALE_WEIGHT_FIELD,
    THOUSANDS_SEPARATOR,
    WARNING_SCALE_WEIGHT,
    WARNING_SIZE_WEIGHT,
    WIDTH_FIELD,
    FieldKind,
    InwardFieldRule,
)
from app.constants.const_rolls import RollNumberMode, WeightBasis
from app.pkg.utils.numbers import plainDecimal

WHITESPACE = re.compile(r"\s+")

# A row's values by field key, as text (None for empty).
type RowValues = dict[str, str | None]


# A film or treatment as the checks need it.
@dataclass(frozen=True)
class MasterFacts:
    name: str
    isActive: bool
    densityGCm3: Decimal | None = None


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
    # by masterKey() of their names
    films: Mapping[str, MasterFacts]
    treatments: Mapping[str, MasterFacts]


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


# One value as read: the tidied text, its number when it is one, and what is
# wrong with it.
@dataclass(frozen=True)
class FieldReading:
    value: str | None
    number: Decimal | None = None
    problem: str | None = None


# What to say when a name isn't in its master list, or is no longer used.
@dataclass(frozen=True)
class MasterMessages:
    unknown: str
    inactive: str


FILM_MESSAGES = MasterMessages(PROBLEM_UNKNOWN_FILM, PROBLEM_INACTIVE_FILM)
TREATMENT_MESSAGES = MasterMessages(PROBLEM_UNKNOWN_TREATMENT, PROBLEM_INACTIVE_TREATMENT)


# A master list to match a name in (by masterKey()), and its messages.
@dataclass(frozen=True)
class MasterMatch:
    catalog: Mapping[str, MasterFacts]
    messages: MasterMessages


# How a film or treatment name is matched: case and repeated spaces ignored.
def masterKey(name: str) -> str:
    return WHITESPACE.sub(" ", name.strip()).casefold()


class DraftRowChecker:
    def __init__(self, rules: CheckRules) -> None:
        self.rules = rules
        self.dittoMarks = frozenset(mark.casefold() for mark in DITTO_MARKS)
        self.numberPattern = re.compile(NUMBER_PATTERN)
        self.readers: Mapping[FieldKind, Callable[[InwardFieldRule, str], FieldReading]] = {
            FieldKind.TEXT: self.readText,
            FieldKind.NUMBER: self.readNumber,
            FieldKind.FILM: self.readFilm,
            FieldKind.TREATMENT: self.readTreatment,
        }

    # The row tidied, with its problems and warnings.
    def check(self, values: Mapping[str, str | None], standing: RowStanding) -> CheckedRow:
        readings = {rule.key: self.readField(rule, values.get(rule.key)) for rule in INWARD_FIELDS}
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

    # A value read by its column's rule. A ditto mark left in a ditto column
    # (nothing above to copy) is a problem; in any other column it means empty.
    def readField(self, rule: InwardFieldRule, raw: str | None) -> FieldReading:
        text = raw.strip() if raw is not None else ""
        if text.casefold() in self.dittoMarks:
            if rule.ditto:
                return FieldReading(text, problem=PROBLEM_DITTO)
            text = ""
        if not text:
            required = rule.isRequired(self.rules.mode)
            return FieldReading(None, problem=PROBLEM_REQUIRED if required else None)
        return self.readers[rule.kind](rule, text)

    def readText(self, rule: InwardFieldRule, text: str) -> FieldReading:
        if rule.maxLength is not None and len(text) > rule.maxLength:
            return FieldReading(text, problem=PROBLEM_TOO_LONG.format(maxLength=rule.maxLength))
        return FieldReading(text)

    # "1,250.456 kg" -> 1250.46 for a 2-place field. The value must be more
    # than 0 and less than the field's maximum.
    def readNumber(self, rule: InwardFieldRule, text: str) -> FieldReading:
        match = self.numberPattern.match(text.replace(THOUSANDS_SEPARATOR, "").casefold())
        if match is None:
            return FieldReading(text, problem=PROBLEM_NOT_NUMBER)
        if match.group(1):
            return FieldReading(text, problem=PROBLEM_NOT_POSITIVE)
        tooBig = FieldReading(text, problem=self.tooBigMessage(rule))
        value = Decimal(match.group(2))
        if rule.maximum is not None and value >= rule.maximum:
            return tooBig
        try:
            number = value.quantize(Decimal(1).scaleb(-rule.places), rounding=ROUND_HALF_UP)
        except InvalidOperation:
            return tooBig
        if number <= 0:
            return FieldReading(text, problem=PROBLEM_NOT_POSITIVE)
        if rule.maximum is not None and number >= rule.maximum:
            return tooBig
        return FieldReading(plainDecimal(number), number=number)

    def readFilm(self, rule: InwardFieldRule, text: str) -> FieldReading:
        return readMaster(text, MasterMatch(self.rules.films, FILM_MESSAGES))

    def readTreatment(self, rule: InwardFieldRule, text: str) -> FieldReading:
        return readMaster(text, MasterMatch(self.rules.treatments, TREATMENT_MESSAGES))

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
        core = numberOf(readings, CORE_WEIGHT_FIELD) or Decimal(0)
        comparable = mill + core if self.rules.basis == WeightBasis.NET else mill
        percent = percentOff(scale, comparable)
        if percent <= self.rules.scaleWarnPct:
            return None
        message = WARNING_SCALE_WEIGHT.format(
            percent=plainDecimal(percent), direction=directionOf(scale, comparable)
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
        facts = self.rules.films.get(masterKey(film.value)) if film.value else None
        sizes = [numberOf(readings, key) for key in (MICRON_FIELD, WIDTH_FIELD, LENGTH_FIELD)]
        if film.problem is not None or facts is None or facts.densityGCm3 is None:
            return None
        micron, width, length = sizes
        if micron is None or width is None or length is None:
            return None
        return micron * width * length * facts.densityGCm3 / FILM_KG_DIVISOR

    def tooBigMessage(self, rule: InwardFieldRule) -> str:
        maximum = plainDecimal(rule.maximum) if rule.maximum is not None else ""
        return PROBLEM_TOO_BIG.format(maximum=maximum)


# A film or treatment value matched to its master row: its proper name, or a
# problem when it isn't in the list (unknown) or no longer used (inactive).
def readMaster(text: str, match: MasterMatch) -> FieldReading:
    facts = match.catalog.get(masterKey(text))
    if facts is None:
        return FieldReading(text, problem=match.messages.unknown)
    if not facts.isActive:
        return FieldReading(facts.name, problem=match.messages.inactive)
    return FieldReading(facts.name)


def numberOf(readings: Mapping[str, FieldReading], key: str) -> Decimal | None:
    reading = readings[key]
    return reading.number if reading.problem is None else None


# How far actual is from expected, in % of expected, to PERCENT_PLACES.
def percentOff(actual: Decimal, expected: Decimal) -> Decimal:
    ratio = abs(actual - expected) * 100 / expected
    return ratio.quantize(Decimal(1).scaleb(-PERCENT_PLACES), rounding=ROUND_HALF_UP)


def directionOf(actual: Decimal, expected: Decimal) -> str:
    return DIRECTION_ABOVE if actual > expected else DIRECTION_BELOW
