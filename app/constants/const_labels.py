# Roll labels: one per page, sized from the label_sizes setting ("100x50" is
# 100 mm wide, 50 mm tall; the first size is the default). Each carries a
# Code 128 barcode and a QR code of the roll number.

import re
from types import MappingProxyType

# A size as the setting writes it, from 20 to 200 mm each way.
LABEL_SIZE_PATTERN = r"^(?:[2-9][0-9]|1[0-9]{2}|200)x(?:[2-9][0-9]|1[0-9]{2}|200)$"
LABEL_SIZE_REGEX = re.compile(LABEL_SIZE_PATTERN)
LABEL_SIZE_SEPARATOR = "x"
LABEL_SIZE_HINT = "Each size must look like 100x50 (width x height in mm, 20 to 200)"

# Rolls one PDF may hold, copies of each label, and labels in all (rolls x
# copies): rendering takes about 16 ms a label, so 400 is a few seconds.
LABEL_MAX_ROLLS = 200
LABEL_MAX_COPIES = 10
LABEL_MAX_LABELS = 400
LABEL_TOO_MANY = "At most {maxLabels} labels fit in one PDF; this asks for {count}"

LABEL_FILE_NAME = "rollsync-labels-{day}.pdf"
LABEL_FILE_DAY_FORMAT = "%Y-%m-%d"
LABEL_TEMPLATE = "labels/labels.html"
LABEL_SIZE_UNKNOWN = "Choose one of the label sizes in Settings"
LABEL_ROLLS_NOT_FOUND = (
    "1 of these rolls doesn't exist",
    "{count} of these rolls don't exist",
)
# How the label's lines read.
LABEL_DATE_FORMAT = "%d %b %Y"
LABEL_SPEC_SEPARATOR = " · "
# "20 µ x 1,250 mm" with a multiplication sign (written as its escape)
LABEL_SIZE_TEXT = "{micron} µ \u00d7 {width} mm"
LABEL_WEIGHT_TEXT = MappingProxyType({"net": "Net {kg} kg", "gross": "Gross {kg} kg"})
# The barcode's bar height in modules (the image stretches to its box).
LABEL_BARCODE_MODULES = 40
# The layout scales with the label's height: these are for a 50 mm label.
LABEL_BASE_HEIGHT_MM = 50
LABEL_LAYOUT_MM = MappingProxyType({"padding": 2.5, "qr": 18.0, "bar": 9.0})
LABEL_LAYOUT_PT = MappingProxyType({"small": 7.0, "roll": 20.0, "weight": 9.0})
