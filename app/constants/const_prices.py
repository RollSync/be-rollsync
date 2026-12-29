# The price list: rupees per kg (before GST) for a spec pattern, for everyone
# or one customer, over a date range. Blank spec fields mean "any". A customer
# price beats a general one and a more exact spec beats a broader one
# (best_spec_price() in the database).

from enum import StrEnum
from types import MappingProxyType


# The list's tabs.
class PriceKind(StrEnum):
    ALL = "all"
    GENERAL = "general"
    CUSTOMER = "customer"


PRICE_SEARCH_MAX_LENGTH = 60
# Prices one list shows (the price list is short: one row per spec pattern).
PRICE_LIST_LIMIT = 1000
PRICE_FILTER_OPTIONS_LIMIT = 500

PRICE_NOT_FOUND = "Price not found"
PRICE_CUSTOMER_NOT_FOUND = "Customer not found"
PRICE_FILM_NOT_FOUND = "Film not found"
PRICE_TREATMENT_NOT_FOUND = "Treatment not found"
PRICE_OVERLAPS = (
    "Overlaps the price of ₹{rate}/kg from {start} for the same customer and spec. "
    "End that price first"
)
PRICE_RETIRED = "This price was removed"

PRICE_CREATED_SUMMARY = "Added a price: {pattern} at ₹{rate}/kg from {start}"
PRICE_UPDATED_SUMMARY = "Changed the price of {pattern}: {fields}"
PRICE_RETIRED_SUMMARY = "Removed the price of {pattern} (₹{rate}/kg): {reason}"
PRICE_ALL_CUSTOMERS = "All customers"
PRICE_ANY_SPEC = "Any film"
# How a price is named in the audit log: "BOPP 20 mic · ₹182.50/kg".
PRICE_LABEL_RATE = " · ₹{rate}/kg"
# The price fields an edit may change, with the names its audit summary uses.
PRICE_FIELD_NAMES = MappingProxyType(
    {"ratePerKg": "rate", "validFrom": "valid from", "validTo": "valid to", "notes": "notes"}
)
# Where an offer's rate came from, as the screen shows it.
PRICE_SOURCE_CUSTOMER = "Customer price · {pattern}"
PRICE_SOURCE_GENERAL = "Price list · {pattern}"
