# The hourly checks: low stock against the levels in Master data, and the
# integrity check over v_integrity_issues (urgent, to admins).

# The integrity check's one alert, and what it remembers of its last run.
INTEGRITY_SUBJECT_KEY = "integrity"
INTEGRITY_ROLLS_KEY = "rolls"
INTEGRITY_ISSUES_KEY = "issues"
INTEGRITY_EVENT_KEY_FORMAT = "integrity:{alertId}"
SUBJECT_INTEGRITY = "Stock integrity check: {rolls} to look at"
INTEGRITY_TITLE = "Integrity check found {rolls}"
# Rolls listed in the email; the rest are counted.
INTEGRITY_ROLLS_SHOWN = 20
ROLL_COUNT = ("{count} roll", "{count} rolls")
