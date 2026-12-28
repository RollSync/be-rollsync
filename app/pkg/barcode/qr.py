# QR codes as SVG data URIs (segno), for printing; medium error correction
# survives a scuffed label.

import segno

QR_ERROR_LEVEL = "m"
QR_BORDER_MODULES = 2


def qrSvgDataUri(text: str) -> str:
    code = segno.make(text, error=QR_ERROR_LEVEL, micro=False)
    return code.svg_data_uri(scale=1, border=QR_BORDER_MODULES, omitsize=True)
