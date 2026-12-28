# HTML to PDF with WeasyPrint. Rendering is CPU work, so the caller runs it
# off the event loop.

from weasyprint import HTML


def renderPdf(html: str) -> bytes:
    content: bytes = HTML(string=html).write_pdf()
    return content
