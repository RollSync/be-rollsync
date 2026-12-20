# Scheduled jobs run by the worker (system design §12.4).

# Prefix of the text each job's advisory-lock key is made from.
JOB_LOCK_PREFIX = "rollsync-job:"
# A job that missed its time by more than this is skipped, not run late.
JOB_MISFIRE_GRACE_SECONDS = 60
