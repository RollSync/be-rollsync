# The files an issued offer is frozen with: its PDF and WhatsApp image are
# drawn, stored under keys that carry their digest, and recorded on the offer
# with their SHA-256, so the file the customer has always matches the record.

import hashlib
import io
from dataclasses import dataclass

from app.constants.const_offers import OFFER_IMAGE_KEY, OFFER_PDF_KEY
from app.models.model_offers import Offer
from app.services.service_offer_documents import OfferDocument, OfferRenderer
from app.services.service_uploads import UploadServiceInf

# hex digits of the digest a key carries
KEY_DIGEST_LENGTH = 16


# One stored file: its key and SHA-256.
@dataclass(frozen=True)
class StoredFile:
    key: str
    sha256: bytes


class OfferFreezer:
    def __init__(self, renderer: OfferRenderer, uploads: UploadServiceInf) -> None:
        self.renderer = renderer
        self.uploads = uploads

    # Draw, store and record the files. Raises ServiceUnavailable when storage fails.
    async def freeze(self, document: OfferDocument) -> None:
        offer = document.offer
        files = await self.renderer.files(document)
        pdf = await self.store(files.pdf, OFFER_PDF_KEY, offer)
        offer.pdfKey, offer.pdfSha256 = pdf.key, pdf.sha256
        if files.image is not None:
            image = await self.store(files.image, OFFER_IMAGE_KEY, offer)
            offer.imageKey, offer.imageSha256 = image.key, image.sha256

    async def store(self, content: bytes, keyFormat: str, offer: Offer) -> StoredFile:
        digest = hashlib.sha256(content)
        key = keyFormat.format(offerNo=offer.offerNo, digest=digest.hexdigest()[:KEY_DIGEST_LENGTH])
        await self.uploads.store(key, io.BytesIO(content))
        return StoredFile(key=key, sha256=digest.digest())
