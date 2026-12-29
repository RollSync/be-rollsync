# Offer totals: the subtotal of the lines, GST rounded as the database checks
# it, and where a price came from as the screens say it.

from decimal import Decimal

from app.models.model_offers import OfferItem
from app.repositories.repo_prices import BestPrice
from app.services.service_offer_lines import sourceOf, totalsOf


def item(weight: str, amount: str) -> OfferItem:
    return OfferItem(weightKg=Decimal(weight), amount=Decimal(amount))


def testTotalsAddTheLinesAndRoundTheGst() -> None:
    totals = totalsOf([item("500.25", "89794.88"), item("10", "0.05")], Decimal("18"))
    assert (totals.rolls, totals.kg, totals.subtotal) == (2, Decimal("510.25"), Decimal("89794.93"))
    assert totals.gstAmount == Decimal("16163.09")
    assert totals.grandTotal == Decimal("105958.02")


def testAPriceForAnySpecSaysSo() -> None:
    general = BestPrice(1, Decimal("180"), False, None, None, None, None)
    own = BestPrice(2, Decimal("179"), True, "BOPP", None, Decimal("20"), None)
    assert sourceOf(general) == "Price list · Any film"
    assert sourceOf(own) == "Customer price · BOPP · 20 mic"
