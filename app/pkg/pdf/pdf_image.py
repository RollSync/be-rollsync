# A PDF's pages drawn and stacked top to bottom into one PNG (for sharing on
# WhatsApp). pypdfium2 draws each page as RGB pixels; the PNG is written here
# with zlib (no imaging library). Drawing is CPU work, so the caller runs it
# off the event loop.

import struct
import zlib
from collections.abc import Iterator
from dataclasses import dataclass

import pypdfium2

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# 8 bits per channel, colour type 2 (RGB), default compression, filter, no interlace
PNG_HEADER_FORMAT = ">IIBBBBB"
RGB_DEPTH, RGB_COLOUR_TYPE = 8, 2
BYTES_PER_PIXEL = 3
CRC_MASK = 0xFFFFFFFF
# each PNG row starts with its filter type: 0 = none
NO_FILTER = b"\x00"
COMPRESSION_LEVEL = 6
# a light grey band between pages, so the reader sees where one ends
PAGE_GAP_ROWS = 12
GAP_GREY = b"\xdd"


@dataclass(frozen=True)
class PageImageOptions:
    # pixels per PDF point (1 = 72 dpi)
    scale: float
    # longer PDFs get no image
    maxPages: int


# One drawn page: its size and RGB rows (stride may pad each row).
@dataclass(frozen=True)
class DrawnPage:
    width: int
    height: int
    stride: int
    pixels: bytes


# The PNG, or None when the PDF has more pages than maxPages.
def stackedPagesPng(pdf: bytes, options: PageImageOptions) -> bytes | None:
    document = pypdfium2.PdfDocument(pdf)
    try:
        if len(document) > options.maxPages:
            return None
        pages = [drawPage(page, options.scale) for page in document]
    finally:
        document.close()
    width = max(page.width for page in pages)
    height = sum(page.height for page in pages) + PAGE_GAP_ROWS * (len(pages) - 1)
    raw = b"".join(rowsOf(pages, width))
    return b"".join(
        [
            PNG_SIGNATURE,
            chunk(
                b"IHDR",
                struct.pack(PNG_HEADER_FORMAT, width, height, RGB_DEPTH, RGB_COLOUR_TYPE, 0, 0, 0),
            ),
            chunk(b"IDAT", zlib.compress(raw, COMPRESSION_LEVEL)),
            chunk(b"IEND", b""),
        ]
    )


def drawPage(page: pypdfium2.PdfPage, scale: float) -> DrawnPage:
    bitmap = page.render(scale=scale, fill_color=(255, 255, 255, 255), rev_byteorder=True)
    return DrawnPage(
        width=bitmap.width,
        height=bitmap.height,
        stride=bitmap.stride,
        pixels=bytes(bitmap.buffer),
    )


# Every row of every page, narrower pages padded with white on the right,
# with a grey band between pages.
def rowsOf(pages: list[DrawnPage], width: int) -> Iterator[bytes]:
    gap = NO_FILTER + GAP_GREY * (width * BYTES_PER_PIXEL)
    for index, page in enumerate(pages):
        if index:
            yield from [gap] * PAGE_GAP_ROWS
        used = page.width * BYTES_PER_PIXEL
        padding = b"\xff" * ((width - page.width) * BYTES_PER_PIXEL)
        for top in range(0, page.height * page.stride, page.stride):
            yield NO_FILTER + page.pixels[top : top + used] + padding


def chunk(kind: bytes, data: bytes) -> bytes:
    checksum = zlib.crc32(kind + data) & CRC_MASK
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", checksum)
