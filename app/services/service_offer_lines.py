# Offer lines: the rolls offered, each weighed and priced against the price
# list (the customer's own price before a general one, a more exact spec
# first), the totals, and the check that every roll can still be offered.
# Drafts, issuing, candidates and holds from an offer all use it.

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal

from app.constants.const_holds import ROLL_HELD_FOR, ROLL_NOT_AVAILABLE, ROLL_NOT_FOUND_FOR_HOLD
from app.constants.const_offers import OFFER_ROLLS_REFUSED
from app.constants.const_prices import (
    PRICE_ANY_SPEC,
    PRICE_SOURCE_CUSTOMER,
    PRICE_SOURCE_GENERAL,
)
from app.constants.const_rolls import ROLL_STATUS_LABELS, RollStatus
from app.core.errors.domain import RollsUnavailable, ValidationError
from app.models.model_inwards import Roll
from app.models.model_offers import OfferItem
from app.pkg.utils.money import roundRupees
from app.pkg.utils.text import pluralOf
from app.repositories.repo_dispatch_rolls import DispatchRollRepositoryInf
from app.repositories.repo_prices import BestPrice, PriceLookup, PriceRepositoryInf, SpecKey
from app.repositories.repo_rolls import RollRepositoryInf, RollRow
from app.schemas.schema_common import REPEATED_IDS
from app.schemas.schema_offers import OfferLineIn
from app.services.service_hold_moves import RollRefusal, loadedRefusalsOf
from app.services.service_roll_weights import saleKgOf
from app.services.service_spec_text import specKeyOf, specText

LINES_FIELD = "lines"
HUNDRED = Decimal(100)


# The lines of one offer to price for its customer, as on a day.
@dataclass(frozen=True)
class LineRequest:
    offerId: int
    customerId: int
    lines: Sequence[OfferLineIn]
    on: date


@dataclass(frozen=True)
class OfferTotals:
    rolls: int
    kg: Decimal
    subtotal: Decimal
    gstPct: Decimal
    gstAmount: Decimal
    grandTotal: Decimal


@dataclass(frozen=True)
class OfferLinePricerDependencies:
    rolls: RollRepositoryInf
    prices: PriceRepositoryInf
    dispatchRolls: DispatchRollRepositoryInf


class OfferLinePricer:
    def __init__(self, deps: OfferLinePricerDependencies) -> None:
        self.rolls = deps.rolls
        self.prices = deps.prices
        self.dispatchRolls = deps.dispatchRolls

    # The offer's items in the order sent: the roll as it is now, weighed by
    # saleKgOf, at the rate sent. listRate is the price list's rate; priceId
    # names that price only when the rate sent is it. Raises ValidationError
    # (a roll listed twice) and RollsUnavailable.
    async def price(self, request: LineRequest) -> list[OfferItem]:
        rollIds = [line.rollId for line in request.lines]
        if len(set(rollIds)) < len(rollIds):
            raise ValidationError.ofField(LINES_FIELD, REPEATED_IDS)
        rolls = {row.roll.id: row.roll for row in await self.ensureOfferable(rollIds)}
        best = await self.bestPrices(request.customerId, list(rolls.values()), request.on)
        items = []
        for lineNo, line in enumerate(request.lines, start=1):
            roll = rolls[line.rollId]
            listed = best.get(specKeyOf(roll))
            weight = saleKgOf(roll)
            items.append(
                OfferItem(
                    offerId=request.offerId,
                    rollId=roll.id,
                    lineNo=lineNo,
                    rollNo=roll.rollNo,
                    film=roll.film,
                    treatment=roll.treatment,
                    micron=roll.micron,
                    widthMm=roll.widthMm,
                    weightKg=weight,
                    ratePerKg=line.ratePerKg,
                    amount=roundRupees(weight * line.ratePerKg),
                    priceId=listed.priceId
                    if listed and listed.ratePerKg == line.ratePerKg
                    else None,
                    listRate=listed.ratePerKg if listed else None,
                )
            )
        return items

    # The best price of each roll's spec for the customer on the day.
    async def bestPrices(
        self, customerId: int, rolls: Sequence[Roll], on: date
    ) -> dict[SpecKey, BestPrice]:
        specs = [specKeyOf(roll) for roll in rolls]
        return await self.prices.best(PriceLookup(customerId=customerId, specs=specs, on=on))

    # The rolls, each still available. Raises RollsUnavailable naming every
    # roll that isn't, and why.
    async def ensureOfferable(self, rollIds: Sequence[int]) -> list[RollRow]:
        rows = await self.rolls.rowsOf(rollIds)
        found = {row.roll.id for row in rows}
        refusals = [
            RollRefusal(rollId, None, ROLL_NOT_FOUND_FOR_HOLD)
            for rollId in rollIds
            if rollId not in found
        ]
        refusals.extend(
            RollRefusal(row.roll.id, row.roll.rollNo, refusalOf(row))
            for row in rows
            if row.roll.status != RollStatus.AVAILABLE
        )
        free = [row.roll for row in rows if row.roll.status == RollStatus.AVAILABLE]
        refusals.extend(await loadedRefusalsOf(self.dispatchRolls, free))
        if refusals:
            raise RollsUnavailable(
                pluralOf(len(refusals), OFFER_ROLLS_REFUSED),
                data={"rolls": [asdict(refusal) for refusal in refusals]},
            )
        return rows


def refusalOf(row: RollRow) -> str:
    if row.hold is not None:
        return ROLL_HELD_FOR.format(customer=row.hold.customerName, holdNo=row.hold.holdNo)
    return ROLL_NOT_AVAILABLE.format(status=ROLL_STATUS_LABELS[RollStatus(row.roll.status)])


# Where a rate came from, as the screens say it ("Price list · BOPP Gloss").
def sourceOf(price: BestPrice) -> str:
    spec = specText(price.film, price.treatment, price.micron, price.widthMm) or PRICE_ANY_SPEC
    form = PRICE_SOURCE_CUSTOMER if price.forCustomer else PRICE_SOURCE_GENERAL
    return form.format(pattern=spec)


# GST is worked out on the subtotal, rounded as the database checks it.
def totalsOf(items: Sequence[OfferItem], gstPct: Decimal) -> OfferTotals:
    subtotal = sum((item.amount for item in items), Decimal(0))
    gstAmount = roundRupees(subtotal * gstPct / HUNDRED)
    return OfferTotals(
        rolls=len(items),
        kg=sum((item.weightKg for item in items), Decimal(0)),
        subtotal=subtotal,
        gstPct=gstPct,
        gstAmount=gstAmount,
        grandTotal=subtotal + gstAmount,
    )
