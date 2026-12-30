# Scheduled jobs run by the worker (system design §12.4).

# Prefix of the text each job's advisory-lock key is made from.
JOB_LOCK_PREFIX = "rollsync-job:"
# A job that missed its time by more than this is skipped, not run late.
JOB_MISFIRE_GRACE_SECONDS = 60

# Job names (also their advisory-lock names and APScheduler ids).
JOB_OUTBOX_DISPATCH = "outboxDispatch"
JOB_CLEANUP = "cleanup"
# The nightly clean-up runs at this hour and minute, in the app's timezone (IST).
CLEANUP_HOUR = 2
CLEANUP_MINUTE = 0
# Drafts of inwards left behind (a cut-off upload, or unconfirmed past
# IMPORT_DRAFT_RETENTION_HOURS) are removed every this many minutes.
JOB_STALE_DRAFTS = "staleDrafts"
STALE_DRAFTS_INTERVAL_MINUTES = 15
# Holds past their expiry are ended every minute, so a hold never lasts much
# beyond its time; holds ending soon are warned about every five minutes.
JOB_HOLD_EXPIRY = "holdExpiry"
HOLD_EXPIRY_INTERVAL_MINUTES = 1
JOB_HOLD_WARNINGS = "holdWarnings"
HOLD_WARNINGS_INTERVAL_MINUTES = 5
# Offers past their last valid day are marked expired every hour.
JOB_OFFER_EXPIRY = "offerExpiry"
OFFER_EXPIRY_INTERVAL_MINUTES = 60
# Open loading lists nobody touched for load_abandon_hours are abandoned
# every 15 minutes.
JOB_LOAD_ABANDON = "loadAbandon"
LOAD_ABANDON_INTERVAL_MINUTES = 15

# The hourly checks: low stock and the integrity check.
JOB_STOCK_ALERTS = "stockAlerts"
STOCK_ALERTS_INTERVAL_MINUTES = 60

# The daily summary email (sent once, soon after digest_time).
JOB_DIGEST = "digest"

# The month-end stock snapshot, looked for every night.
JOB_STOCK_SNAPSHOT = "stockSnapshot"
STOCK_SNAPSHOT_HOUR = 0
STOCK_SNAPSHOT_MINUTE = 20
