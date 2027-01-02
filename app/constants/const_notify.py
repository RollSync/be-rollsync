# Notifications: kinds, channels, templates and how the outbox is worked
# (system design §9 and §12.4).

from types import MappingProxyType

# Notification kinds (rows of notification_kinds) the code queues.
KIND_SECURITY = "security"
KIND_TEST = "test"
KIND_HOLD_EXPIRING = "hold_expiring"
KIND_HOLD_EXPIRED = "hold_expired"
KIND_OFFER = "offer"
KIND_DISPATCH_REVIEW = "dispatch_review"
KIND_COUNT_WAITING = "count_waiting"
KIND_RECON_WAITING = "recon_waiting"
KIND_LOW_STOCK = "low_stock"
KIND_INTEGRITY = "integrity"
KIND_OVERRIDE_USED = "override_used"
KIND_DIGEST = "digest"

# Kinds that only concern admins (approvals, swaps, overrides, integrity):
# other roles don't see them on My email alerts.
ADMIN_ONLY_KINDS = frozenset(
    {
        KIND_DISPATCH_REVIEW,
        KIND_INTEGRITY,
        KIND_OVERRIDE_USED,
        KIND_RECON_WAITING,
        KIND_COUNT_WAITING,
    }
)
# Kinds nobody chooses: offer emails go to customers, test emails are asked for.
UNCHOOSABLE_KINDS = frozenset({KIND_OFFER, KIND_TEST})

# Channels a message can go out on (notification_outbox.channel). WhatsApp has
# a slot in the schema; its sender is added when it is built.
CHANNEL_EMAIL = "email"
CHANNEL_WHATSAPP = "whatsapp"

# Templates (files in app/templates/<channel>/<template>.*).
TEMPLATE_NEW_DEVICE = "security_new_device"
TEMPLATE_MFA_RESET = "security_mfa_reset"
TEMPLATE_TEST = "test_email"
TEMPLATE_HOLD_EXPIRING = "hold_expiring"
TEMPLATE_HOLD_EXPIRED = "hold_expired"
TEMPLATE_OFFER = "offer"
TEMPLATE_DISPATCH_REVIEW = "dispatch_review"
TEMPLATE_COUNT_WAITING = "count_waiting"
TEMPLATE_RECON_WAITING = "recon_waiting"
TEMPLATE_LOW_STOCK = "low_stock"
TEMPLATE_INTEGRITY = "integrity"
TEMPLATE_OVERRIDE_USED = "override_used"
TEMPLATE_DIGEST = "digest"

# Subject of the email a user gets when their account signs in from a new
# browser or network (system design §11).
SUBJECT_NEW_DEVICE = "New sign-in to your RollSync account"
# Subject of the email a user gets when an admin turns their 2FA off.
SUBJECT_MFA_RESET = "Two-factor sign-in was reset on your RollSync account"
# Subject of the test email a user sends themselves from My email alerts.
SUBJECT_TEST = "Test email from RollSync"
# Subjects of the hold alerts, sent to whoever made the hold.
SUBJECT_HOLD_EXPIRING = "Hold {holdNo} for {customer} ends soon"
SUBJECT_HOLD_EXPIRED = "Hold {holdNo} for {customer} expired"
SUBJECT_OFFER = "Offer {offerNo} from {company}"
# Subjects of the admin alerts: a dispatch with swaps to decide, a stock check
# to approve.
SUBJECT_DISPATCH_REVIEW = "Dispatch {dispatchNo} for {customer} needs review"
SUBJECT_COUNT_WAITING = "Stock check {countNo} is waiting for approval"
# One offer email per offer, address and send.
OFFER_EVENT_KEY_FORMAT = "offer:{offerId}:{to}:{sentAt}"

# Event key of a security message: one per audit entry.
SECURITY_EVENT_KEY_FORMAT = "security:{auditId}"
# Event key of a test email: one per user per minute, so the button can't flood the outbox.
TEST_EVENT_KEY_FORMAT = "test:{userId}:{minute}"
# Event and alert keys of a hold: the ending-soon notice is sent once per
# expiry time (a changed expiry can warn again), the expiry once.
HOLD_SUBJECT_PREFIX = "hold:"
HOLD_SUBJECT_KEY_FORMAT = HOLD_SUBJECT_PREFIX + "{holdId}"
HOLD_EXPIRING_EVENT_KEY_FORMAT = "hold_expiring:{holdId}:{expiresAt}"
HOLD_EXPIRED_EVENT_KEY_FORMAT = "hold_expired:{holdId}"
# One review alert per dispatch, one approval alert per count.
DISPATCH_REVIEW_EVENT_KEY_FORMAT = "dispatch_review:{dispatchId}"
COUNT_WAITING_EVENT_KEY_FORMAT = "count_waiting:{countId}"
TEST_EVENT_MINUTE_FORMAT = "%Y%m%d%H%M"
TEST_EMAIL_WINDOW_SECONDS = 60
# Dedupe key of one outbox row: the event, the recipient and the channel, so
# the same message is never queued twice.
OUTBOX_DEDUPE_KEY_FORMAT = "{event}:user:{userId}:{channel}"

# Alert states (alerts.state).
ALERT_OPEN = "open"
ALERT_CLOSED = "closed"

# Outbox status values (notification_outbox.status).
OUTBOX_PENDING = "pending"
OUTBOX_SENDING = "sending"
OUTBOX_SENT = "sent"
OUTBOX_DEAD = "dead"
OUTBOX_EXPIRED = "expired"

# How often outboxDispatch looks for due messages.
OUTBOX_POLL_SECONDS = 30
# Messages claimed per run; the next run picks up the rest 30 seconds later.
OUTBOX_BATCH_SIZE = 20
# A claimed message is retried after this long if the worker died mid-send.
OUTBOX_LEASE_SECONDS = 300
# A message that failed this many times is marked dead (an alarm fires and an
# admin can re-send it).
OUTBOX_MAX_ATTEMPTS = 8
# Retry gaps double from this: 1, 2, 4 … minutes.
OUTBOX_RETRY_BASE_MINUTES = 1
# last_error is cut to this many characters.
OUTBOX_ERROR_MAX_LENGTH = 1000
# Sent and expired rows are deleted after this many days (dead rows are kept).
OUTBOX_RETENTION_DAYS = 90

# Folder (inside app/) holding the message templates.
TEMPLATES_FOLDER = "templates"
# How times are shown in messages, e.g. "21 Dec 2026, 4:20 pm IST".
DISPLAY_TIME_FORMAT = "%d %b %Y, %-I:%M %p"

# Channels this deployment can send on (each has a ChannelSender in the
# worker). Add CHANNEL_WHATSAPP here when its sender is built; until then no
# WhatsApp row is ever queued.
LIVE_CHANNELS = frozenset({CHANNEL_EMAIL})
# A channel's setting when the user has saved no choice for a kind. Urgent
# kinds always go by email whatever the user chose.
CHANNEL_DEFAULTS = MappingProxyType({CHANNEL_EMAIL: True, CHANNEL_WHATSAPP: False})
# Kinds only admins get unless a user turns them on (the daily digest).
ADMIN_DEFAULT_KINDS = frozenset({KIND_DIGEST})
# How long one SMTP conversation may take before the send counts as failed
# (and is retried).
SMTP_TIMEOUT_SECONDS = 30

# An admin dispatched rolls held for another customer: the other admins hear.
SUBJECT_OVERRIDE_USED = "{by} used the hold override on {dispatchNo}"
OVERRIDE_EVENT_KEY_FORMAT = "override_used:dispatch:{dispatchId}"
OVERRIDE_ROLLS = ("{count} roll", "{count} rolls")
