# Rupee amounts as Indian documents print them: digits grouped in lakhs and
# crores (12,34,567.50) and the amount in words ("Rupees Twelve Lakh ... Only").

from decimal import ROUND_HALF_UP, Decimal

from app.pkg.utils.numbers import indianDigits

PAISE = Decimal("0.01")
ONES = (
    "",
    "One",
    "Two",
    "Three",
    "Four",
    "Five",
    "Six",
    "Seven",
    "Eight",
    "Nine",
    "Ten",
    "Eleven",
    "Twelve",
    "Thirteen",
    "Fourteen",
    "Fifteen",
    "Sixteen",
    "Seventeen",
    "Eighteen",
    "Nineteen",
)
TENS = ("", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety")
# Indian place names from the largest, with the size of each.
PLACES = ((10_000_000, "Crore"), (100_000, "Lakh"), (1000, "Thousand"), (100, "Hundred"))


# To the paisa, halves away from zero (as Postgres rounds numerics).
def roundRupees(amount: Decimal) -> Decimal:
    return amount.quantize(PAISE, rounding=ROUND_HALF_UP)


# 1234567.5 -> "12,34,567.50": the last three digits, then pairs.
def indianGrouped(amount: Decimal) -> str:
    rounded = roundRupees(amount)
    sign = "-" if rounded < 0 else ""
    whole, _, paise = format(abs(rounded), "f").partition(".")
    return f"{sign}{indianDigits(whole)}.{paise}"


# 1234567.5 -> "Rupees Twelve Lakh Thirty Four Thousand Five Hundred Sixty Seven
# and Fifty Paise Only". Negative amounts are not words on a quotation.
def amountInWords(amount: Decimal) -> str:
    rounded = roundRupees(abs(amount))
    rupees = int(rounded)
    paise = int((rounded - rupees) * 100)
    words = f"Rupees {wordsOf(rupees) or 'Zero'}"
    if paise:
        words += f" and {wordsOf(paise)} Paise"
    return f"{words} Only"


def wordsOf(number: int) -> str:
    parts = []
    for size, name in PLACES:
        if number >= size:
            count, number = divmod(number, size)
            parts.append(f"{wordsOf(count)} {name}")
    if number >= len(ONES):
        tens, number = divmod(number, 10)
        parts.append(TENS[tens])
    if number:
        parts.append(ONES[number])
    return " ".join(parts)
