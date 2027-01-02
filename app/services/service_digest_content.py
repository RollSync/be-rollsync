# What the daily summary says (design 34): the figures read once for
# everybody, then a few words per reader. Pure functions over the rows read.

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from app.constants.const_digest import (
    DIGEST_ACTIVE_HOLDS,
    DIGEST_CLOCK_FORMAT,
    DIGEST_COUNTS_OPEN,
    DIGEST_GREETING,
    DIGEST_HEADLINE,
    DIGEST_HOLDS_ENDING,
    DIGEST_KG_FREE,
    DIGEST_LEVEL_KG,
    DIGEST_LEVEL_ROLLS,
    DIGEST_LONG_DAY_FORMAT,
    DIGEST_LOW_SPECS,
    DIGEST_NO_COUNTS,
    DIGEST_NO_HOLDS_ENDING,
    DIGEST_NO_LOW_SPECS,
    DIGEST_NO_RECONS,
    DIGEST_NO_SWAPS,
    DIGEST_RECON_LABELS,
    DIGEST_RECONS_OPEN,
    DIGEST_ROLLS,
    DIGEST_ROLLS_FREE,
    DIGEST_SHORT_DAY_FORMAT,
    DIGEST_SWAPS,
)
from app.pkg.utils.numbers import groupedDecimal
from app.pkg.utils.text import pluralOf
from app.repositories.repo_digest import DayDispatch, DayInward, OpenWork
from app.repositories.repo_overview import EndingHold, FilmFigure, RollFigure
from app.repositories.repo_stock_levels import LevelStatus
from app.services.service_spec_text import specText

ZERO = Decimal(0)


# Everything the summary reads. now: the local time it is sent; heldStock:
# rolls on hold now.
@dataclass(frozen=True)
class DigestFigures:
    now: datetime
    films: Sequence[FilmFigure]
    holdsEnding: Sequence[EndingHold]
    activeHolds: int
    heldStock: RollFigure
    dispatches: Sequence[DayDispatch]
    inwards: Sequence[DayInward]
    yesterday: datetime
    lowLevels: Sequence[LevelStatus]
    openWork: OpenWork


# The reader: their first name, and whether stock checks are theirs to see.
@dataclass(frozen=True)
class DigestReader:
    firstName: str
    seesCounts: bool


def shortDay(moment: datetime) -> str:
    return moment.strftime(DIGEST_SHORT_DAY_FORMAT)


# The parts every reader gets alike.
def sharedPayload(figures: DigestFigures) -> dict[str, Any]:
    totalKg = sum((film.kg for film in figures.films), ZERO)
    swaps = sum(dispatch.swaps for dispatch in figures.dispatches)
    swapsText = pluralOf(swaps, DIGEST_SWAPS) if swaps else DIGEST_NO_SWAPS
    return {
        "longDay": figures.now.strftime(DIGEST_LONG_DAY_FORMAT),
        "figuresAt": clockOf(figures.now),
        "headline": headlineOf(figures),
        "films": [
            {"film": film.film, "kg": groupedDecimal(film.kg), "rolls": film.rolls}
            for film in figures.films
        ],
        "filmsTotal": {
            "kg": groupedDecimal(totalKg),
            "rolls": sum(film.rolls for film in figures.films),
        },
        "holdsEnding": [
            {
                "holdNo": hold.holdNo,
                "customer": hold.customer,
                "rolls": pluralOf(hold.rolls, DIGEST_ROLLS),
                "kg": groupedDecimal(hold.kg),
                "at": clockOf(hold.expiresAt.astimezone(figures.now.tzinfo)),
            }
            for hold in figures.holdsEnding
        ],
        "holdsNote": (
            f"{pluralOf(figures.activeHolds, DIGEST_ACTIVE_HOLDS)}"
            f" · {pluralOf(figures.heldStock.rolls, DIGEST_ROLLS)}"
        ),
        "dispatches": [dispatchOf(dispatch) for dispatch in figures.dispatches],
        "dispatchesNote": f"{shortDay(figures.yesterday)} · {swapsText}",
        "dispatchesTotal": {
            "rolls": pluralOf(sum(item.rolls for item in figures.dispatches), DIGEST_ROLLS),
            "kg": groupedDecimal(sum((item.kg for item in figures.dispatches), ZERO)),
        },
        "inwards": [inwardOf(inward) for inward in figures.inwards],
        "reconsLine": (
            pluralOf(figures.openWork.reconsOpen, DIGEST_RECONS_OPEN)
            if figures.openWork.reconsOpen
            else DIGEST_NO_RECONS
        ),
        "lowStock": [lowOf(status) for status in figures.lowLevels],
    }


# The parts that differ by reader: the greeting, and the counts line for
# those who count stock.
def readerPayload(figures: DigestFigures, reader: DigestReader) -> dict[str, Any]:
    counts = figures.openWork.countsOpen
    countsLine = pluralOf(counts, DIGEST_COUNTS_OPEN) if counts else DIGEST_NO_COUNTS
    return {
        "greeting": DIGEST_GREETING.format(name=reader.firstName),
        "countsLine": countsLine if reader.seesCounts else None,
    }


def headlineOf(figures: DigestFigures) -> str:
    holds = len(figures.holdsEnding)
    low = len(figures.lowLevels)
    holdsText = pluralOf(holds, DIGEST_HOLDS_ENDING) if holds else DIGEST_NO_HOLDS_ENDING
    lowText = pluralOf(low, DIGEST_LOW_SPECS) if low else DIGEST_NO_LOW_SPECS
    return DIGEST_HEADLINE.format(holds=holdsText, low=lowText)


def dispatchOf(dispatch: DayDispatch) -> dict[str, Any]:
    return {
        "dispatchNo": dispatch.dispatchNo,
        "customer": dispatch.customer,
        "invoiceNo": dispatch.invoiceNo,
        "rolls": pluralOf(dispatch.rolls, DIGEST_ROLLS),
        "kg": groupedDecimal(dispatch.kg),
    }


def inwardOf(inward: DayInward) -> dict[str, Any]:
    return {
        "inwardNo": inward.inwardNo,
        "supplier": inward.supplier or "",
        "invoiceNo": inward.invoiceNo or "",
        "rolls": pluralOf(inward.rolls, DIGEST_ROLLS),
        "kg": groupedDecimal(inward.kg),
        "recon": DIGEST_RECON_LABELS.get(inward.reconStatus, ""),
    }


# A low level: what is free against the minimum it fell below (kg first).
def lowOf(status: LevelStatus) -> dict[str, Any]:
    level = status.level
    spec = specText(level.film, level.treatment, level.micron, level.widthMm)
    if level.minKg is not None and status.freeKg < level.minKg:
        free = DIGEST_KG_FREE.format(kg=groupedDecimal(status.freeKg))
        minimum = DIGEST_LEVEL_KG.format(kg=groupedDecimal(level.minKg))
    else:
        free = DIGEST_ROLLS_FREE.format(rolls=pluralOf(status.freeRolls, DIGEST_ROLLS))
        minimum = DIGEST_LEVEL_ROLLS.format(rolls=pluralOf(level.minRolls or 0, DIGEST_ROLLS))
    return {"spec": spec, "free": free, "level": minimum}


def clockOf(moment: datetime) -> str:
    return moment.strftime(DIGEST_CLOCK_FORMAT).lower()
