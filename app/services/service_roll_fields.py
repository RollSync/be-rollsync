# Reading one roll value the way receiving does: text tidied, numbers rounded
# to their column's places and kept inside its limits, film and treatment names
# matched to the master lists. Shared by the delivery checks (every row of a
# file) and roll edits, so a value is accepted or refused the same way in both.
# Pure logic: the master lists are loaded by the caller (loadCatalogs).

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from app.constants.const_inward import (
    DITTO_MARKS,
    NUMBER_PATTERN,
    PERCENT_PLACES,
    PROBLEM_DITTO,
    PROBLEM_INACTIVE_FILM,
    PROBLEM_INACTIVE_TREATMENT,
    PROBLEM_NOT_NUMBER,
    PROBLEM_NOT_POSITIVE,
    PROBLEM_REQUIRED,
    PROBLEM_TOO_BIG,
    PROBLEM_TOO_LONG,
    PROBLEM_UNKNOWN_FILM,
    PROBLEM_UNKNOWN_TREATMENT,
    THOUSANDS_SEPARATOR,
    FieldKind,
    InwardFieldRule,
)
from app.constants.const_rolls import RollNumberMode, WeightBasis
from app.pkg.utils.numbers import plainDecimal
from app.schemas.schema_masters import FilmOut, TreatmentOut
from app.services.service_masters import NamedServiceInf

WHITESPACE = re.compile(r"\s+")


# A film or treatment as the checks need it.
@dataclass(frozen=True)
class MasterFacts:
    name: str
    isActive: bool
    densityGCm3: Decimal | None = None


# The film and treatment lists, by masterKey() of their names.
@dataclass(frozen=True)
class MasterCatalogs:
    films: Mapping[str, MasterFacts]
    treatments: Mapping[str, MasterFacts]


# What reading a value depends on: who numbers the rolls (it decides which
# columns are required), the master lists, and whether a ditto mark ("-") means
# "same as the row above" (a delivery file) or is read as typed (an edit).
@dataclass(frozen=True)
class FieldRules:
    mode: RollNumberMode
    catalogs: MasterCatalogs
    readsDitto: bool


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


# Both master lists, read whole (a few hundred names at most).
async def loadCatalogs(
    films: NamedServiceInf[FilmOut], treatments: NamedServiceInf[TreatmentOut]
) -> MasterCatalogs:
    return MasterCatalogs(
        films={
            masterKey(film.name): MasterFacts(film.name, film.isActive, film.densityGCm3)
            for film in await films.allRows()
        },
        treatments={
            masterKey(item.name): MasterFacts(item.name, item.isActive)
            for item in await treatments.allRows()
        },
    )


class FieldReader:
    def __init__(self, rules: FieldRules) -> None:
        self.rules = rules
        self.dittoMarks = frozenset(mark.casefold() for mark in DITTO_MARKS)
        self.numberPattern = re.compile(NUMBER_PATTERN)
        self.readers: Mapping[FieldKind, Callable[[InwardFieldRule, str], FieldReading]] = {
            FieldKind.TEXT: self.readText,
            FieldKind.NUMBER: self.readNumber,
            FieldKind.FILM: self.readFilm,
            FieldKind.TREATMENT: self.readTreatment,
        }

    # A value read by its column's rule. A ditto mark left in a ditto column
    # (nothing above to copy) is a problem; in any other column it means empty.
    def readField(self, rule: InwardFieldRule, raw: str | None) -> FieldReading:
        text = raw.strip() if raw is not None else ""
        if self.rules.readsDitto and text.casefold() in self.dittoMarks:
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
        return readMaster(text, MasterMatch(self.rules.catalogs.films, FILM_MESSAGES))

    def readTreatment(self, rule: InwardFieldRule, text: str) -> FieldReading:
        return readMaster(text, MasterMatch(self.rules.catalogs.treatments, TREATMENT_MESSAGES))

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


# What a roll's scale weight is compared with: its mill weight, plus the core
# when the mill weighed the film only (no core given counts as 0).
@dataclass(frozen=True)
class ScaleFacts:
    scaleKg: Decimal
    millKg: Decimal
    coreKg: Decimal | None
    basis: WeightBasis


# How far the scale weight is from what the mill's figures say it should be:
# the expected weight, the signed difference in kg, and the unsigned % of the
# expected weight (to PERCENT_PLACES).
@dataclass(frozen=True)
class ScaleDifference:
    expectedKg: Decimal
    differenceKg: Decimal
    percent: Decimal


# The one rule receiving warns by and roll details show: the scale weighs film
# and core, so against a net mill weight the core is added back.
def scaleDifference(facts: ScaleFacts) -> ScaleDifference:
    expected = expectedScaleKg(facts.millKg, facts.coreKg, facts.basis)
    return ScaleDifference(
        expectedKg=expected,
        differenceKg=facts.scaleKg - expected,
        percent=percentOff(facts.scaleKg, expected),
    )


# What the scale should read: the mill weight, plus the core (none counts as
# 0) when the mill weighed the film only.
def expectedScaleKg(millKg: Decimal, coreKg: Decimal | None, basis: WeightBasis) -> Decimal:
    core = coreKg or Decimal(0)
    return millKg + core if basis == WeightBasis.NET else millKg


# How far actual is from expected, in % of expected, to PERCENT_PLACES.
def percentOff(actual: Decimal, expected: Decimal) -> Decimal:
    ratio = abs(actual - expected) * 100 / expected
    return ratio.quantize(Decimal(1).scaleb(-PERCENT_PLACES), rounding=ROUND_HALF_UP)
