# The offer letterhead through the API: what is still missing, uploading,
# reading and removing the logo (admins, with step-up), refusals for the wrong
# kind of file, and staff kept out.

from httpx import AsyncClient

from app.pkg.pdf.html_pdf import renderPdf
from app.pkg.pdf.pdf_image import PageImageOptions, stackedPagesPng
from tests.api.test_route_rolls import fieldErrors

SETTINGS = "/api/v1/settings"


def smallPng() -> bytes:
    png = stackedPagesPng(renderPdf("<p>Acme</p>"), PageImageOptions(scale=0.2, maxPages=1))
    assert png is not None
    return png


async def testAnAdminUploadsReadsAndRemovesTheLogo(adminClient: AsyncClient) -> None:
    before = (await adminClient.get(f"{SETTINGS}/letterhead")).json()["data"]
    assert (before["hasLogo"], before["missing"]) == (False, ["company name", "GSTIN"])
    content = smallPng()
    uploaded = await adminClient.put(
        f"{SETTINGS}/logo", files={"file": ("logo.png", content, "image/png")}
    )
    assert uploaded.status_code == 200, uploaded.text
    assert uploaded.json()["data"]["hasLogo"] is True
    logo = await adminClient.get(f"{SETTINGS}/logo")
    assert (logo.status_code, logo.headers["content-type"], logo.content) == (
        200,
        "image/png",
        content,
    )
    removed = await adminClient.delete(f"{SETTINGS}/logo")
    assert removed.json()["data"]["hasLogo"] is False
    assert (await adminClient.get(f"{SETTINGS}/logo")).status_code == 404


async def testOnlyAPngOrJpegLogoIsTaken(adminClient: AsyncClient, staffClient: AsyncClient) -> None:
    text = await adminClient.put(
        f"{SETTINGS}/logo", files={"file": ("logo.png", b"not an image", "image/png")}
    )
    assert text.status_code == 400
    pdf = await adminClient.put(
        f"{SETTINGS}/logo", files={"file": ("logo.pdf", renderPdf("<p>x</p>"), "application/pdf")}
    )
    assert pdf.status_code == 400
    assert fieldErrors(pdf) == {"file": "Upload a .png, .jpg or .jpeg file"}
    refused = await staffClient.put(
        f"{SETTINGS}/logo", files={"file": ("logo.png", smallPng(), "image/png")}
    )
    assert refused.status_code == 403
