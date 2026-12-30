# The letterhead printed on offers and claim sheets: the company settings and
# the logo. Neither is made while the company name or GSTIN is empty. The logo
# is one small file kept under LOGO_KEY; uploading replaces it.

import base64
from abc import ABC, abstractmethod
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_audit import ACTION_LOGO_CHANGE, AuditEntity
from app.constants.const_files import (
    FILE_MEDIA_TYPES,
    FILE_SIGNATURES,
    FOLDER_LETTERHEAD,
    FileType,
)
from app.constants.const_offers import (
    BYTES_PER_KB,
    LETTERHEAD_LABELS,
    LETTERHEAD_REQUIRED,
    LOGO_FILE_NAME,
    LOGO_KEY,
    LOGO_MAX_BYTES,
    LOGO_NOT_FOUND,
    LOGO_REMOVED_SUMMARY,
    LOGO_TOO_LARGE,
    LOGO_TYPES,
    LOGO_UPLOADED_SUMMARY,
)
from app.constants.const_settings import (
    SETTING_COMPANY_ADDRESS,
    SETTING_COMPANY_BANK_DETAILS,
    SETTING_COMPANY_EMAIL,
    SETTING_COMPANY_GSTIN,
    SETTING_COMPANY_NAME,
    SETTING_COMPANY_PHONE,
    SETTING_OFFER_SIGNATORY,
)
from app.core.auth import Actor
from app.core.database import transaction
from app.core.errors.domain import ResourceNotFound, ValidationError
from app.core.response.factory import FileDownload
from app.schemas.schema_offers import LetterheadStateOut
from app.services.service_audit import AuditEntry, AuditServiceInf
from app.services.service_settings import SettingsServiceInf
from app.services.service_uploads import UploadedFile, UploadKind, UploadServiceInf, fileProblem


# The logo as stored, and its type.
@dataclass(frozen=True)
class Logo:
    content: bytes
    fileType: FileType

    @property
    def mediaType(self) -> str:
        return FILE_MEDIA_TYPES[self.fileType.value]

    # A data: URI, so a rendered page carries the image itself.
    def dataUri(self) -> str:
        return f"data:{self.mediaType};base64,{base64.b64encode(self.content).decode()}"


# What an offer prints at its top and bottom.
@dataclass(frozen=True)
class Letterhead:
    name: str
    address: str
    gstin: str
    phone: str
    email: str
    bankDetails: str
    signatory: str
    logo: Logo | None


@dataclass(frozen=True)
class LetterheadServiceDependencies:
    session: AsyncSession
    settings: SettingsServiceInf
    uploads: UploadServiceInf
    audit: AuditServiceInf


class LetterheadServiceInf(ABC):
    @abstractmethod
    async def state(self) -> LetterheadStateOut: ...

    @abstractmethod
    async def letterhead(self) -> Letterhead: ...

    @abstractmethod
    async def readyLetterhead(self, message: str) -> Letterhead: ...

    @abstractmethod
    async def logo(self) -> FileDownload: ...

    @abstractmethod
    async def saveLogo(self, actor: Actor, upload: UploadedFile) -> LetterheadStateOut: ...

    @abstractmethod
    async def deleteLogo(self, actor: Actor) -> LetterheadStateOut: ...


class LetterheadService(LetterheadServiceInf):
    def __init__(self, deps: LetterheadServiceDependencies) -> None:
        self.session = deps.session
        self.settings = deps.settings
        self.uploads = deps.uploads
        self.audit = deps.audit

    # The required fields still empty (their labels) and whether a logo exists.
    async def state(self) -> LetterheadStateOut:
        async with transaction(self.session):
            texts = {key: await self.settings.getText(key) for key in LETTERHEAD_REQUIRED}
        missing = [LETTERHEAD_LABELS[key] for key, value in texts.items() if not value.strip()]
        logo = await self.uploads.readSmall(LOGO_KEY)
        return LetterheadStateOut(
            ready=not missing,
            missing=missing,
            hasLogo=logo is not None,
            logoMaxBytes=LOGO_MAX_BYTES,
        )

    async def letterhead(self) -> Letterhead:
        async with transaction(self.session):
            texts = {key: (await self.settings.getText(key)).strip() for key in LETTERHEAD_LABELS}
        return Letterhead(
            name=texts[SETTING_COMPANY_NAME],
            address=texts[SETTING_COMPANY_ADDRESS],
            gstin=texts[SETTING_COMPANY_GSTIN],
            phone=texts[SETTING_COMPANY_PHONE],
            email=texts[SETTING_COMPANY_EMAIL],
            bankDetails=texts[SETTING_COMPANY_BANK_DETAILS],
            signatory=texts[SETTING_OFFER_SIGNATORY],
            logo=await self.storedLogo(),
        )

    # The letterhead to print. Raises ValidationError with the message, the
    # fields still empty filled in as {fields}.
    async def readyLetterhead(self, message: str) -> Letterhead:
        state = await self.state()
        if not state.ready:
            raise ValidationError(message.format(fields=" and ".join(state.missing)))
        return await self.letterhead()

    # Raises ResourceNotFound when no logo was uploaded.
    async def logo(self) -> FileDownload:
        logo = await self.storedLogo()
        if logo is None:
            raise ResourceNotFound(LOGO_NOT_FOUND)
        return FileDownload(
            content=logo.content,
            fileName=f"{LOGO_FILE_NAME}{logo.fileType.value}",
            mediaType=logo.mediaType,
        )

    # Raises ValidationError (field file: not a PNG or JPEG, empty, too big)
    # and ServiceUnavailable when storage fails.
    async def saveLogo(self, actor: Actor, upload: UploadedFile) -> LetterheadStateOut:
        checked = await self.uploads.check(upload, UploadKind(FOLDER_LETTERHEAD, LOGO_TYPES))
        if checked.sizeBytes > LOGO_MAX_BYTES:
            raise fileProblem(LOGO_TOO_LARGE.format(maxKb=LOGO_MAX_BYTES // BYTES_PER_KB))
        await self.uploads.store(LOGO_KEY, upload.source)
        await self.record(actor, LOGO_UPLOADED_SUMMARY)
        return await self.state()

    async def deleteLogo(self, actor: Actor) -> LetterheadStateOut:
        if await self.uploads.remove(LOGO_KEY):
            await self.record(actor, LOGO_REMOVED_SUMMARY)
        return await self.state()

    async def storedLogo(self) -> Logo | None:
        content = await self.uploads.readSmall(LOGO_KEY)
        if content is None:
            return None
        fileType = (
            FileType.PNG if content.startswith(FILE_SIGNATURES[FileType.PNG]) else FileType.JPG
        )
        return Logo(content=content, fileType=fileType)

    async def record(self, actor: Actor, summary: str) -> None:
        entry = AuditEntry(
            action=ACTION_LOGO_CHANGE,
            entityType=AuditEntity.SETTINGS,
            entityId=None,
            summary=summary,
        )
        async with transaction(self.session):
            await self.audit.record(actor, entry)
