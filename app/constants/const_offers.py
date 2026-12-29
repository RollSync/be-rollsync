# Offers: priced quotations of chosen available rolls for a customer, issued as
# a frozen PDF and a PNG for WhatsApp. An offer never reserves stock; "Hold from
# offer" makes a hold. Statuses, limits, files and what the API says.

from enum import StrEnum
from types import MappingProxyType

from app.constants.const_customers import CustomerMessages
from app.constants.const_files import FOLDER_OFFERS, FileType
from app.constants.const_settings import (
    SETTING_COMPANY_ADDRESS,
    SETTING_COMPANY_BANK_DETAILS,
    SETTING_COMPANY_EMAIL,
    SETTING_COMPANY_GSTIN,
    SETTING_COMPANY_NAME,
    SETTING_COMPANY_PHONE,
    SETTING_OFFER_SIGNATORY,
)


class OfferStatus(StrEnum):
    DRAFT = "draft"
    ISSUED = "issued"
    SENT = "sent"
    ACCEPTED = "accepted"
    EXPIRED = "expired"
    CANCELLED = "cancelled"
    SUPERSEDED = "superseded"


# How an offer went to the customer: emailed by RollSync, or its image shared
# on WhatsApp by hand.
class OfferChannel(StrEnum):
    EMAIL = "email"
    WHATSAPP = "whatsapp"


# Offers still open to the customer: they can be sent, held from or expire.
OFFER_LIVE_STATUSES = frozenset({OfferStatus.ISSUED, OfferStatus.SENT})
# Offers that can still be cancelled.
OFFER_CANCELLABLE_STATUSES = frozenset({OfferStatus.DRAFT, OfferStatus.ISSUED, OfferStatus.SENT})

# Rolls on one offer.
OFFER_MAX_ROLLS = 200
OFFER_SEARCH_MAX_LENGTH = 60
OFFER_FILTER_OPTIONS_LIMIT = 500
# Offers the expiry job ends per transaction.
OFFER_EXPIRE_BATCH = 200
# The WhatsApp image stacks the pages of offers up to this long; longer ones
# are shared as the PDF only.
OFFER_IMAGE_MAX_PAGES = 4
# Pixels per PDF point when the pages are drawn for the image (about 150 dpi).
OFFER_IMAGE_SCALE = 2.0
# Specs one stock sheet lists.
STOCK_SHEET_MAX_SPECS = 2000

# The Offers list's spec column: the first line's spec, and how many others.
OFFER_SPEC_MORE = "{spec} · +{more} more"

OFFER_NOT_FOUND = "Offer not found"
OFFER_CUSTOMER = CustomerMessages(
    notFound="Customer not found",
    inactive="This customer is inactive, so they can't be sent offers",
)
OFFER_NOT_DRAFT = "This offer is issued and can't be changed. Make a new offer instead"
OFFER_VALID_IN_PAST = "Choose today or a later date"
OFFER_LETTERHEAD_MISSING = "Fill in {fields} in Settings → Offer letterhead before issuing an offer"
OFFER_NOT_LIVE = "Only an issued offer can be {action}"
OFFER_NOT_CANCELLABLE = "This offer is already {status}"
OFFER_NO_EMAIL = "This customer has no email address. Enter one to send the offer to"
OFFER_ROLLS_NOT_ON_OFFER = (
    "1 of these rolls isn't on this offer",
    "{count} of these rolls aren't on this offer",
)
OFFER_HOLD_OTHER_CUSTOMER = "This offer is for another customer"
OFFER_ROLLS_REFUSED = (
    "1 roll is no longer available",
    "{count} rolls are no longer available",
)
OFFER_FILE_NOT_READY = "This offer has no PDF yet: issue it first"
OFFER_IMAGE_TOO_LONG = "This offer is too long for an image. Share the PDF instead"

OFFER_CREATED_SUMMARY = "Drafted {offerNo} for {customer}"
OFFER_UPDATED_SUMMARY = "Changed draft {offerNo} for {customer}"
OFFER_ISSUED_SUMMARY = (
    "Issued {offerNo} to {customer}: 1 roll, ₹{subtotal} before GST",
    "Issued {offerNo} to {customer}: {count} rolls, ₹{subtotal} before GST",
)
OFFER_SENT_SUMMARY = "Emailed {offerNo} to {to}"
OFFER_ACTION_SENT = "sent"
OFFER_ACTION_HELD = "held"
OFFER_SHARED_SUMMARY = "Marked {offerNo} as shared on WhatsApp"
OFFER_CANCELLED_SUMMARY = "Cancelled {offerNo} for {customer}: {reason}"
OFFER_ACCEPTED_SUMMARY = "{offerNo} accepted: held as {holdNo}"
OFFER_EXPIRED_SUMMARY = "{offerNo} expired: it was valid until {validUntil}"

OFFER_TEMPLATE = "offers/offer.html"
# How the PDF prints the roll count.
OFFER_ROLL_COUNT = ("1 roll", "{count} rolls")
OFFER_PDF_FILE_NAME = "{offerNo}.pdf"
OFFER_IMAGE_FILE_NAME = "{offerNo}.png"
OFFER_PREVIEW_FILE_NAME = "{offerNo}-draft.pdf"
# Where issued files are kept in file storage.
OFFER_PDF_KEY = FOLDER_OFFERS + "/{offerNo}-{digest}.pdf"
OFFER_IMAGE_KEY = FOLDER_OFFERS + "/{offerNo}-{digest}.png"
# The two Excel views have different names, so one never replaces the other.
STOCK_SUMMARY_FILE_NAME = "rollsync-stock-{day}.xlsx"
STOCK_ROLLS_FILE_NAME = "rollsync-stock-rolls-{day}.xlsx"
# The stock sheet: its text for WhatsApp and its Excel columns (header, width).
STOCK_SHEET_TITLE = "Stock"
STOCK_TEXT_HEADING = "Available stock · {day}"
STOCK_TEXT_LINE = "{spec}: {rolls}, {kg} kg"
STOCK_TEXT_TOTAL = "Total: {rolls}, {kg} kg"
STOCK_SUMMARY_COLUMNS = (
    ("Film", 18),
    ("Treatment", 14),
    ("Micron", 9),
    ("Width (mm)", 11),
    ("Rolls", 8),
    ("Total kg", 12),
)
STOCK_ROLL_COLUMNS = (
    ("Roll no.", 16),
    ("Film", 18),
    ("Treatment", 14),
    ("Micron", 9),
    ("Width (mm)", 11),
    ("Mill weight (kg)", 15),
    ("Scale weight (kg)", 16),
    ("Location", 12),
)


# The letterhead: each setting printed on offers with its label, the ones an
# offer can't be issued without, and the logo (one file, PNG or JPEG).
LETTERHEAD_LABELS = MappingProxyType(
    {
        SETTING_COMPANY_NAME: "company name",
        SETTING_COMPANY_ADDRESS: "address",
        SETTING_COMPANY_GSTIN: "GSTIN",
        SETTING_COMPANY_PHONE: "phone",
        SETTING_COMPANY_EMAIL: "email",
        SETTING_COMPANY_BANK_DETAILS: "bank details",
        SETTING_OFFER_SIGNATORY: "signatory",
    }
)
LETTERHEAD_REQUIRED = (SETTING_COMPANY_NAME, SETTING_COMPANY_GSTIN)
LOGO_KEY = "letterhead/logo"
LOGO_TYPES = (FileType.PNG, FileType.JPG, FileType.JPEG)
LOGO_FILE_NAME = "logo"
LOGO_MAX_BYTES = 512 * 1024
LOGO_TOO_LARGE = "The logo must be at most {maxKb} KB"
BYTES_PER_KB = 1024
LOGO_NOT_FOUND = "No logo has been uploaded"
LOGO_UPLOADED_SUMMARY = "Uploaded the logo printed on offers"
LOGO_REMOVED_SUMMARY = "Removed the logo printed on offers"


# The stock sheet's views: one line per spec, or one per roll.
class StockSheetView(StrEnum):
    SUMMARY = "summary"
    ROLLS = "rolls"
