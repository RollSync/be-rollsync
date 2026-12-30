# Run-time settings (app_settings rows). The values change at run time; the
# defaults are seeded by the migrations. Every seeded key has a rule here, and
# PATCH /settings refuses a value that breaks it.

from dataclasses import dataclass, field
from types import MappingProxyType

from app.constants.const_auth import MfaMode
from app.constants.const_labels import LABEL_SIZE_HINT, LABEL_SIZE_PATTERN
from app.constants.const_rolls import RollNumberMode

SETTING_MFA_STEP_UP_MINUTES = "mfa_step_up_minutes"
SETTING_MFA_MODE = "mfa_mode"
SETTING_SCAN_IDLE_MINUTES = "scan_idle_minutes"
SETTING_EMAIL_FROM = "email_from"
# Non-urgent messages wait while local time is in this window ("21:00-07:00").
SETTING_QUIET_HOURS = "quiet_hours"
SETTING_DIGEST_TIME = "digest_time"
SETTING_DIGEST_ENABLED = "digest_enabled"
# Receiving: who numbers rolls, our prefix, weighing on arrival and the weight warnings.
SETTING_ROLL_NUMBER_MODE = "roll_number_mode"
SETTING_ROLL_NUMBER_PREFIX = "roll_number_prefix"
SETTING_WEIGH_ON_RECEIPT = "weigh_on_receipt"
SETTING_RECEIPT_WEIGHT_WARN_PCT = "receipt_weight_warn_pct"
SETTING_WEIGHT_CHECK_TOLERANCE_PCT = "weight_check_tolerance_pct"
# The reasons an admin picks from when writing a roll off.
SETTING_WRITE_OFF_REASONS = "write_off_reasons"
# Holds: how long a new hold lasts (the most staff may choose), and when
# "ending soon" alerts go out.
SETTING_HOLD_DEFAULT_DAYS = "hold_default_days"
SETTING_ALERT_HOLD_EXPIRING_HOURS = "alert_hold_expiring_hours"
SETTING_LOW_STOCK_RECOVER_MARGIN_PCT = "low_stock_recover_margin_pct"
# Labels: the sizes offered ("100x50", the first is the default) and the title
# printed at the top of each label.
SETTING_LABEL_SIZES = "label_sizes"
SETTING_LABEL_TITLE = "label_title"
# Packing and dispatch.
SETTING_PACKING_WEIGHT_TOLERANCE_PCT = "packing_weight_tolerance_pct"
SETTING_DISPATCH_VARIANCE_WARN_PCT = "dispatch_variance_warn_pct"
SETTING_DISPATCH_REQUIRES_SCAN = "dispatch_requires_scan"
# Loading lists: an open list nobody scanned on or changed for this many
# hours is abandoned (its rolls stay as they are).
SETTING_LOAD_ABANDON_HOURS = "load_abandon_hours"
# Offers and the letterhead printed on them.
SETTING_OFFER_VALIDITY_DAYS = "offer_validity_days"
SETTING_OFFER_GST_PCT = "offer_gst_pct"
SETTING_OFFER_TERMS = "offer_terms"
SETTING_COMPANY_NAME = "company_name"
SETTING_COMPANY_ADDRESS = "company_address"
SETTING_COMPANY_GSTIN = "company_gstin"
SETTING_COMPANY_PHONE = "company_phone"
SETTING_COMPANY_EMAIL = "company_email"
SETTING_COMPANY_BANK_DETAILS = "company_bank_details"
SETTING_OFFER_SIGNATORY = "offer_signatory"

# Value types a setting can have.
SETTING_INT = "int"
SETTING_NUMBER = "number"
SETTING_BOOL = "bool"
SETTING_TEXT = "text"
SETTING_TIME = "time"
SETTING_TIME_WINDOW = "timeWindow"
SETTING_CHOICE = "choice"
# A list of short texts, each unique (ignoring case); maxLength is per item.
SETTING_LIST = "list"

# "HH:MM" in 24-hour time, and "HH:MM-HH:MM" for a window that may cross midnight.
TIME_PATTERN = r"^([01][0-9]|2[0-3]):[0-5][0-9]$"
TIME_WINDOW_PATTERN = r"^([01][0-9]|2[0-3]):[0-5][0-9]-([01][0-9]|2[0-3]):[0-5][0-9]$"
# A sender address: "name@domain" or "Name <name@domain>".
EMAIL_FROM_PATTERN = r"^([^<>@]+ <[^<>@\s]+@[^<>@\s]+\.[^<>@\s]+>|[^<>@\s]+@[^<>@\s]+\.[^<>@\s]+)$"


# What a setting's value must look like.
@dataclass(frozen=True)
class SettingRule:
    kind: str
    minimum: float | None = None
    maximum: float | None = None
    maxLength: int | None = None
    pattern: str | None = None
    choices: tuple[str, ...] = field(default_factory=tuple)
    maxItems: int | None = None
    # what to say when a value (or a list item) doesn't match the pattern
    hint: str | None = None
    # a text that may be left empty (the letterhead, until it is filled in)
    optional: bool = False


PERCENT = SettingRule(SETTING_NUMBER, minimum=0, maximum=100)
# A 15-character GSTIN, or nothing yet.
GSTIN_OR_EMPTY_PATTERN = r"^([0-9A-Z]{15})?$"
# An email address, or nothing yet.
EMAIL_OR_EMPTY_PATTERN = r"^([^<>@\s]+@[^<>@\s]+\.[^<>@\s]+)?$"

SETTING_RULES = MappingProxyType(
    {
        SETTING_HOLD_DEFAULT_DAYS: SettingRule(SETTING_INT, minimum=1, maximum=60),
        SETTING_DISPATCH_VARIANCE_WARN_PCT: PERCENT,
        SETTING_WEIGHT_CHECK_TOLERANCE_PCT: PERCENT,
        "ocr_enabled": SettingRule(SETTING_BOOL),
        "ocr_max_pages": SettingRule(SETTING_INT, minimum=1, maximum=200),
        SETTING_PACKING_WEIGHT_TOLERANCE_PCT: PERCENT,
        SETTING_OFFER_VALIDITY_DAYS: SettingRule(SETTING_INT, minimum=1, maximum=365),
        SETTING_OFFER_GST_PCT: SettingRule(SETTING_NUMBER, minimum=0, maximum=40),
        SETTING_OFFER_TERMS: SettingRule(SETTING_TEXT, maxLength=2000),
        SETTING_COMPANY_NAME: SettingRule(SETTING_TEXT, maxLength=120, optional=True),
        SETTING_COMPANY_ADDRESS: SettingRule(SETTING_TEXT, maxLength=300, optional=True),
        SETTING_COMPANY_GSTIN: SettingRule(
            SETTING_TEXT,
            maxLength=15,
            pattern=GSTIN_OR_EMPTY_PATTERN,
            hint="A GSTIN has 15 capital letters and digits",
            optional=True,
        ),
        SETTING_COMPANY_PHONE: SettingRule(SETTING_TEXT, maxLength=40, optional=True),
        SETTING_COMPANY_EMAIL: SettingRule(
            SETTING_TEXT,
            maxLength=254,
            pattern=EMAIL_OR_EMPTY_PATTERN,
            hint="Enter an email address",
            optional=True,
        ),
        SETTING_COMPANY_BANK_DETAILS: SettingRule(SETTING_TEXT, maxLength=500, optional=True),
        SETTING_OFFER_SIGNATORY: SettingRule(SETTING_TEXT, maxLength=120, optional=True),
        SETTING_DIGEST_TIME: SettingRule(SETTING_TIME, pattern=TIME_PATTERN),
        SETTING_DIGEST_ENABLED: SettingRule(SETTING_BOOL),
        SETTING_QUIET_HOURS: SettingRule(SETTING_TIME_WINDOW, pattern=TIME_WINDOW_PATTERN),
        SETTING_ALERT_HOLD_EXPIRING_HOURS: SettingRule(SETTING_INT, minimum=1, maximum=168),
        SETTING_LOW_STOCK_RECOVER_MARGIN_PCT: PERCENT,
        SETTING_MFA_STEP_UP_MINUTES: SettingRule(SETTING_INT, minimum=1, maximum=60),
        SETTING_MFA_MODE: SettingRule(
            SETTING_CHOICE, choices=tuple(mode.value for mode in MfaMode)
        ),
        SETTING_SCAN_IDLE_MINUTES: SettingRule(SETTING_INT, minimum=5, maximum=720),
        SETTING_LOAD_ABANDON_HOURS: SettingRule(SETTING_INT, minimum=1, maximum=168),
        SETTING_DISPATCH_REQUIRES_SCAN: SettingRule(SETTING_BOOL),
        SETTING_EMAIL_FROM: SettingRule(SETTING_TEXT, maxLength=254, pattern=EMAIL_FROM_PATTERN),
        SETTING_ROLL_NUMBER_MODE: SettingRule(
            SETTING_CHOICE, choices=tuple(mode.value for mode in RollNumberMode)
        ),
        SETTING_ROLL_NUMBER_PREFIX: SettingRule(SETTING_TEXT, maxLength=5, pattern=r"^[A-Z]{1,5}$"),
        SETTING_WEIGH_ON_RECEIPT: SettingRule(SETTING_BOOL),
        SETTING_RECEIPT_WEIGHT_WARN_PCT: PERCENT,
        SETTING_WRITE_OFF_REASONS: SettingRule(SETTING_LIST, maxLength=40, maxItems=20),
        SETTING_LABEL_SIZES: SettingRule(
            SETTING_LIST, maxItems=10, pattern=LABEL_SIZE_PATTERN, hint=LABEL_SIZE_HINT
        ),
        SETTING_LABEL_TITLE: SettingRule(SETTING_TEXT, maxLength=40),
    }
)

# The audit summary of a settings change, with each key in plain words
# ("quiet hours") and values as they read ("on", "empty").
SETTINGS_CHANGED_ONE = "Changed {name} from {old} to {new}"
SETTINGS_CHANGED_MANY = "Changed {count} settings: {names}"
SETTINGS_CHANGED_MORE = " and {more} more"
SETTINGS_SUMMARY_MAX_KEYS = 3
SETTING_VALUE_ON = "on"
SETTING_VALUE_OFF = "off"
SETTING_VALUE_EMPTY = "empty"
