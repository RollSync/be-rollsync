from decimal import Decimal


# The number as plain text without trailing zeros or exponent: 12.50 -> "12.5",
# 20.0 -> "20", 1E+3 -> "1000".
def plainDecimal(value: Decimal) -> str:
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text if text not in ("", "-0") else "0"
