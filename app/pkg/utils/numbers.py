from decimal import Decimal


# The number as plain text without trailing zeros or exponent: 12.50 -> "12.5",
# 20.0 -> "20", 1E+3 -> "1000".
def plainDecimal(value: Decimal) -> str:
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text if text not in ("", "-0") else "0"


# Whole-number digits grouped as Indian documents print them, in thousands,
# then lakhs and crores: "1234567" -> "12,34,567".
def indianDigits(whole: str) -> str:
    head, tail = whole[:-3], whole[-3:]
    pairs: list[str] = []
    while head:
        pairs.insert(0, head[-2:])
        head = head[:-2]
    return ",".join([*pairs, tail])


# plainDecimal with the whole part grouped: 1000.0 -> "1,000", 1250.5 -> "1,250.5".
def groupedDecimal(value: Decimal) -> str:
    text = plainDecimal(value)
    sign = "-" if text.startswith("-") else ""
    whole, point, fraction = text.lstrip("-").partition(".")
    return f"{sign}{indianDigits(whole)}{point}{fraction}"
