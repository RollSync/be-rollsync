# Changing a roll: the fields an edit may touch, which ones are fixed in which
# status, write-off reasons, and the messages and audit summaries.

from app.constants.const_inward import (
    CORE_WEIGHT_FIELD,
    FILM_FIELD,
    LENGTH_FIELD,
    LOCATION_FIELD,
    MICRON_FIELD,
    MILL_WEIGHT_FIELD,
    REMARKS_FIELD,
    ROLL_NO_FIELD,
    SCALE_WEIGHT_FIELD,
    SUPPLIER_ROLL_NO_FIELD,
    TREATMENT_FIELD,
    WIDTH_FIELD,
)
from app.constants.const_rolls import RollStatus

# The mill's number of a RollSync-numbered roll (read with the roll-number rule).
MILL_ROLL_NO_FIELD = "millRollNo"
MILL_ROLL_NO_LABEL = "Mill no."
# Every field an edit may change, in the order the edit form shows them.
ROLL_EDIT_FIELDS = (
    ROLL_NO_FIELD,
    MILL_ROLL_NO_FIELD,
    FILM_FIELD,
    TREATMENT_FIELD,
    MICRON_FIELD,
    WIDTH_FIELD,
    LENGTH_FIELD,
    MILL_WEIGHT_FIELD,
    CORE_WEIGHT_FIELD,
    SCALE_WEIGHT_FIELD,
    SUPPLIER_ROLL_NO_FIELD,
    LOCATION_FIELD,
    REMARKS_FIELD,
)
# What a hold was made for (the spec) and the roll's identity: fixed while it is on hold.
SPEC_LOCKED_FIELDS = frozenset(
    {ROLL_NO_FIELD, MILL_ROLL_NO_FIELD, FILM_FIELD, TREATMENT_FIELD, MICRON_FIELD, WIDTH_FIELD}
)
SPEC_LOCKED_STATUSES = frozenset({RollStatus.ON_HOLD})
# Rolls that have left stock: only an admin may change them, and must say why.
CLOSED_STATUSES = frozenset({RollStatus.DISPATCHED, RollStatus.WRITTEN_OFF})

# The write-off reason whose note must say what happened.
WRITE_OFF_REASON_OTHER = "Other"
FIELD_LOCKED_ON_HOLD = "Can't change this while the roll is on hold"
# Shown above the form of a roll on hold, whose number and spec aren't offered.
SPEC_LOCKED_NOTE = (
    "This roll is on hold, so its number and spec can't be changed. "
    "Release it from its hold to change them."
)
OWN_NUMBER_FIXED = "RollSync numbers can't be changed. Change the mill no. instead"
NO_MILL_NUMBER = "This roll uses the mill's number. Change the roll no. instead"
LABEL_PRINTED_NUMBER_LOCKED = (
    "Its label is printed, so only an admin can change the roll no. "
    "The label must then be printed again"
)
CLOSED_ROLL_ADMIN_ONLY = "Only an admin can change a dispatched or written-off roll"
REASON_REQUIRED = "Say why"
WRITE_OFF_REASON_UNKNOWN = "Choose a reason from the list"
WRITE_OFF_NOTE_REQUIRED = "Say what happened"
# Audit summaries and the reason a write-off records.
ROLL_EDITED_SUMMARY = "Edited roll {rollNo}: {fields}"
ROLL_WRITTEN_OFF_SUMMARY = "Wrote off roll {rollNo}: {reason}"
ROLL_RESTORED_SUMMARY = "Restored roll {rollNo}: {reason}"
ROLL_FOUND_SUMMARY = "Found missing roll {rollNo}: {reason}"
REASON_SUFFIX = ". Reason: {reason}"
REASON_WITH_NOTE = "{reason}: {note}"
