# Packing: weighing rolls on the warehouse scale before they are dispatched.
# How many rolls one screen weighs, and what the API says when it can't.

# Rolls one packing screen or sheet shows (a full hold fits).
PACKING_MAX_ROLLS = 500
# Weights saved in one go.
PACKING_MAX_WEIGHTS = 200

PACKING_CHOOSE_ROLLS = "Choose a hold or the rolls to pack"
PACKING_HOLD_NOT_FOUND = "Hold not found"
PACKING_ROLL_CANT_BE_WEIGHED = "{rollNo} is {status}, so it can't be weighed for packing"
# (one roll, several rolls) changed by someone since the screen read them
PACKING_ROLLS_CHANGED = (
    "Someone else changed 1 of these rolls",
    "Someone else changed {count} of these rolls",
)
PACKING_ROLLS_NOT_FOUND = (
    "1 of these rolls doesn't exist",
    "{count} of these rolls don't exist",
)
PACKING_WEIGHED_SUMMARY = "Weighed {rollNo} at packing: {weight} kg"
PACKING_SHEET_TITLE = "Packing"
PACKING_SHEET_FILE_NAME = "rollsync-packing-{day}.xlsx"
# The packing sheet's columns: (header, width in characters).
PACKING_SHEET_COLUMNS = (
    ("Roll no.", 16),
    ("Film", 18),
    ("Treatment", 14),
    ("Micron", 9),
    ("Width (mm)", 11),
    ("Location", 12),
    ("Mill weight (kg)", 15),
    ("Basis", 8),
    ("Expected on scale (kg)", 20),
    ("Scale weight (kg)", 16),
    ("Checked by", 14),
)
