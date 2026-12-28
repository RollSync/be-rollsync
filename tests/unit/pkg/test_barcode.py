# Code 128 B: the symbol values (start, data, checksum, stop), the widths
# drawn from them, what it can draw, and the QR image.

import pytest

from app.pkg.barcode.code128 import CODE128_PATTERNS, QUIET_ZONE_MODULES, Code128
from app.pkg.barcode.qr import qrSvgDataUri


def testEverySymbolHasElevenModulesAndStopThirteen() -> None:
    assert len(CODE128_PATTERNS) == 107
    assert len(set(CODE128_PATTERNS)) == 107
    sums = [sum(int(width) for width in pattern) for pattern in CODE128_PATTERNS]
    assert sums == [11] * 106 + [13]


def testTheChecksumWeighsEachCharacterByPosition() -> None:
    # "PJJ123C" checks to 54 in code set A (start 103); set B starts at 104.
    assert Code128.values("PJJ123C") == [104, 48, 42, 42, 17, 18, 19, 35, 55, 106]


def testTheWidthsStartWithABarAndFillEverySymbol() -> None:
    widths = Code128.widths("S 44756")
    assert sum(widths) == 11 * (1 + 7 + 1) + 13
    assert len(widths) % 2 == 1


@pytest.mark.parametrize(("text", "drawable"), [("S 44756", True), ("", False), ("रोल", False)])
def testOnlyPrintableAsciiIsDrawn(text: str, drawable: bool) -> None:
    assert Code128.canEncode(text) is drawable
    if not drawable:
        with pytest.raises(ValueError):
            Code128.values(text)


def testTheSvgHasOneRectPerBarAndAQuietZone() -> None:
    svg = Code128.svg("A1", 40)
    widths = Code128.widths("A1")
    assert svg.count("<rect") == (len(widths) + 1) // 2
    assert f'viewBox="0 0 {sum(widths) + 2 * QUIET_ZONE_MODULES} 40"' in svg
    assert Code128.svgDataUri("A1", 40).startswith("data:image/svg+xml;base64,")


def testTheQrIsAnSvgImage() -> None:
    assert qrSvgDataUri("S 44756").startswith("data:image/svg+xml")
