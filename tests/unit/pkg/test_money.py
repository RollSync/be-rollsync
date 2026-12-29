# Numbers as documents print them: rupees grouped in lakhs and crores, amounts
# in words, sizes grouped, and choices listed as a sentence.

from decimal import Decimal

import pytest

from app.pkg.utils.money import amountInWords, indianGrouped, roundRupees
from app.pkg.utils.numbers import groupedDecimal
from app.pkg.utils.text import orList


@pytest.mark.parametrize(
    ("amount", "grouped"),
    [
        ("0", "0.00"),
        ("999", "999.00"),
        ("1000", "1,000.00"),
        ("123456.5", "1,23,456.50"),
        ("1234567.505", "12,34,567.51"),
        ("100000000", "10,00,00,000.00"),
        ("-2500", "-2,500.00"),
    ],
)
def testAmountsAreGroupedInLakhsAndCrores(amount: str, grouped: str) -> None:
    assert indianGrouped(Decimal(amount)) == grouped


@pytest.mark.parametrize(
    ("amount", "words"),
    [
        ("0", "Rupees Zero Only"),
        ("15", "Rupees Fifteen Only"),
        ("100000000", "Rupees Ten Crore Only"),
        (
            "123456.5",
            "Rupees One Lakh Twenty Three Thousand Four Hundred Fifty Six and Fifty Paise Only",
        ),
    ],
)
def testAmountsReadInWords(amount: str, words: str) -> None:
    assert amountInWords(Decimal(amount)) == words


def testHalfAPaisaRoundsAwayFromZeroAsPostgresDoes() -> None:
    assert roundRupees(Decimal("10.005")) == Decimal("10.01")


@pytest.mark.parametrize(
    ("value", "grouped"),
    [("1000.0", "1,000"), ("1250.50", "1,250.5"), ("999", "999"), ("-1500", "-1,500")],
)
def testSizesAreGroupedWithoutTrailingZeros(value: str, grouped: str) -> None:
    assert groupedDecimal(Decimal(value)) == grouped


@pytest.mark.parametrize(
    ("items", "text"),
    [
        ([], ""),
        ([".pdf"], ".pdf"),
        ([".xlsx", ".csv"], ".xlsx or .csv"),
        (["a", "b", "c"], "a, b or c"),
    ],
)
def testChoicesReadAsASentence(items: list[str], text: str) -> None:
    assert orList(items) == text
