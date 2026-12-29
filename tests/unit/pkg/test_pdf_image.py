# A PDF's pages stacked into one PNG: a valid image as tall as the pages and
# the band between them, and none for a PDF longer than allowed.

import struct

from app.pkg.pdf.html_pdf import renderPdf
from app.pkg.pdf.pdf_image import PAGE_GAP_ROWS, PageImageOptions, stackedPagesPng

TWO_PAGES = '<p>one</p><p style="page-break-before: always">two</p>'


def testPagesAreStackedIntoOnePng() -> None:
    pdf = renderPdf(TWO_PAGES)
    png = stackedPagesPng(pdf, PageImageOptions(scale=1.0, maxPages=4))
    assert png is not None
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", png[16:24])
    # A4 at 72 dpi is 595.28 x 841.89 points, drawn as whole pixels
    assert (width, height) == (596, 842 * 2 + PAGE_GAP_ROWS)


def testALongerPdfGetsNoImage() -> None:
    pdf = renderPdf(TWO_PAGES)
    assert stackedPagesPng(pdf, PageImageOptions(scale=1.0, maxPages=1)) is None
