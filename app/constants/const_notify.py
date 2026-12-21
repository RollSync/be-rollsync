# Notifications: kinds, channels, templates and how the outbox is worked
# (system design §9 and §12.4).

from types import MappingProxyType

# Notification kinds (rows of notification_kinds) the code queues.
KIND_SECURITY = "security"

# Channels a message can go out on (notification_outbox.channel). WhatsApp has
# a slot in the schema; its sender is added when it is built.
CHANNEL_EMAIL = "email"
CHANNEL_WHATSAPP = "whatsapp"

# Templates (files in app/templates/<channel>/<template>.*).
TEMPLATE_NEW_DEVICE = "security_new_device"
TEMPLATE_MFA_RESET = "security_mfa_reset"

# Subject of the email a user gets when their account signs in from a new
# browser or network (system design §11).
SUBJECT_NEW_DEVICE = "New sign-in to your RollSync account"
# Subject of the email a user gets when an admin turns their 2FA off.
SUBJECT_MFA_RESET = "Two-factor sign-in was reset on your RollSync account"

# Event key of a security message: one per audit entry.
SECURITY_EVENT_KEY_FORMAT = "security:{auditId}"
# Dedupe key of one outbox row: the event, the recipient and the channel, so
# the same message is never queued twice.
OUTBOX_DEDUPE_KEY_FORMAT = "{event}:user:{userId}:{channel}"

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
# How long one SMTP conversation may take before the send counts as failed
# (and is retried).
SMTP_TIMEOUT_SECONDS = 30
