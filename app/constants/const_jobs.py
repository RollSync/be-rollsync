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
