# Code 128 (code set B: printable ASCII) as an SVG image. Each symbol is six
# bar and space widths (the stop symbol seven), in modules; the checksum is
# the start value plus each symbol's value times its position, mod 103. A
# quiet zone of ten modules on each side lets scanners find the edges.

import base64

CODE128_PATTERNS = (
    "212222", "222122", "222221", "121223", "121322", "131222", "122213", "122312",
    "132212", "221213", "221312", "231212", "112232", "122132", "122231", "113222",
    "123122", "123221", "223211", "221132", "221231", "213212", "223112", "312131",
    "311222", "321122", "321221", "312212", "322112", "322211", "212123", "212321",
    "232121", "111323", "131123", "131321", "112313", "132113", "132311", "211313",
    "231113", "231311", "112133", "112331", "132131", "113123", "113321", "133121",
    "313121", "211331", "231131", "213113", "213311", "213131", "311123", "311321",
    "331121", "312113", "312311", "332111", "314111", "221411", "431111", "111224",
    "111422", "121124", "121421", "141122", "141221", "112214", "112412", "122114",
    "122411", "142112", "142211", "241211", "221114", "413111", "241112", "134111",
    "111242", "121142", "121241", "114212", "124112", "124211", "411212", "421112",
    "421211", "212141", "214121", "412121", "111143", "111341", "131141", "114113",
    "114311", "411113", "411311", "113141", "114131", "311141", "411131", "211412",
    "211214", "211232", "2331112",
)  # fmt: skip
START_B = 104
STOP = 106
CHECKSUM_MODULUS = 103
# Code set B covers space (32) to tilde (126); a character's value is its code - 32.
FIRST_CHARACTER = 32
LAST_CHARACTER = 126
QUIET_ZONE_MODULES = 10


class Code128:
    # Whether every character can be drawn in code set B.
    @staticmethod
    def canEncode(text: str) -> bool:
        return bool(text) and all(FIRST_CHARACTER <= ord(char) <= LAST_CHARACTER for char in text)

    # The symbol values: start, the characters, the checksum and stop.
    # Raises ValueError for empty text or a character outside code set B.
    @staticmethod
    def values(text: str) -> list[int]:
        if not Code128.canEncode(text):
            raise ValueError("Code 128 B draws printable ASCII only")
        data = [ord(char) - FIRST_CHARACTER for char in text]
        checksum = (START_B + sum(position * value for position, value in enumerate(data, 1))) % (
            CHECKSUM_MODULUS
        )
        return [START_B, *data, checksum, STOP]

    # Bar and space widths in modules, starting with a bar.
    @staticmethod
    def widths(text: str) -> list[int]:
        return [int(width) for value in Code128.values(text) for width in CODE128_PATTERNS[value]]

    # The barcode as an SVG drawn in modules (one unit each) with its quiet
    # zone; it stretches to whatever box shows it.
    @staticmethod
    def svg(text: str, heightModules: int) -> str:
        widths = Code128.widths(text)
        total = sum(widths) + 2 * QUIET_ZONE_MODULES
        bars: list[str] = []
        x = QUIET_ZONE_MODULES
        for index, width in enumerate(widths):
            if index % 2 == 0:
                bars.append(f'<rect x="{x}" y="0" width="{width}" height="{heightModules}"/>')
            x += width
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {heightModules}" '
            f'preserveAspectRatio="none" shape-rendering="crispEdges">{"".join(bars)}</svg>'
        )

    @staticmethod
    def svgDataUri(text: str, heightModules: int) -> str:
        encoded = base64.b64encode(Code128.svg(text, heightModules).encode()).decode()
        return f"data:image/svg+xml;base64,{encoded}"
