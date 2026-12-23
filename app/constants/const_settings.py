# Run-time settings (app_settings rows). The values change at run time; the
# defaults are seeded by the migrations. Every seeded key has a rule here, and
# PATCH /settings refuses a value that breaks it.

from dataclasses import dataclass, field
from types import MappingProxyType

SETTING_MFA_STEP_UP_MINUTES = "mfa_step_up_minutes"
SETTING_SCAN_IDLE_MINUTES = "scan_idle_minutes"
SETTING_EMAIL_FROM = "email_from"
# Non-urgent messages wait while local time is in this window ("21:00-07:00").
SETTING_QUIET_HOURS = "quiet_hours"
SETTING_DIGEST_TIME = "digest_time"
SETTING_DIGEST_ENABLED = "digest_enabled"

# Value types a setting can have.
SETTING_INT = "int"
SETTING_NUMBER = "number"
SETTING_BOOL = "bool"
SETTING_TEXT = "text"
SETTING_TIME = "time"
SETTING_TIME_WINDOW = "timeWindow"
SETTING_CHOICE = "choice"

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


PERCENT = SettingRule(SETTING_NUMBER, minimum=0, maximum=100)

SETTING_RULES = MappingProxyType(
    {
        "hold_default_days": SettingRule(SETTING_INT, minimum=1, maximum=60),
        "dispatch_variance_warn_pct": PERCENT,
        "weight_check_tolerance_pct": PERCENT,
        "ocr_enabled": SettingRule(SETTING_BOOL),
        "ocr_max_pages": SettingRule(SETTING_INT, minimum=1, maximum=200),
        "packing_weight_tolerance_pct": PERCENT,
        "offer_validity_days": SettingRule(SETTING_INT, minimum=1, maximum=365),
        "offer_gst_pct": PERCENT,
        "offer_terms": SettingRule(SETTING_TEXT, maxLength=2000),
        SETTING_DIGEST_TIME: SettingRule(SETTING_TIME, pattern=TIME_PATTERN),
        SETTING_DIGEST_ENABLED: SettingRule(SETTING_BOOL),
        SETTING_QUIET_HOURS: SettingRule(SETTING_TIME_WINDOW, pattern=TIME_WINDOW_PATTERN),
        "alert_hold_expiring_hours": SettingRule(SETTING_INT, minimum=1, maximum=168),
        "low_stock_recover_margin_pct": PERCENT,
        SETTING_MFA_STEP_UP_MINUTES: SettingRule(SETTING_INT, minimum=1, maximum=60),
        SETTING_SCAN_IDLE_MINUTES: SettingRule(SETTING_INT, minimum=5, maximum=720),
        "load_abandon_hours": SettingRule(SETTING_INT, minimum=1, maximum=168),
        "dispatch_requires_scan": SettingRule(SETTING_BOOL),
        SETTING_EMAIL_FROM: SettingRule(SETTING_TEXT, maxLength=254, pattern=EMAIL_FROM_PATTERN),
        "roll_number_mode": SettingRule(SETTING_CHOICE, choices=("mill", "own")),
        "roll_number_prefix": SettingRule(SETTING_TEXT, maxLength=5, pattern=r"^[A-Z]{1,5}$"),
        "weigh_on_receipt": SettingRule(SETTING_BOOL),
        "receipt_weight_warn_pct": PERCENT,
    }
)
