# The files around receiving: an inward's original delivery file, streamed
# back from storage, and the blank delivery template Receive stock offers (one
# column per INWARD_FIELDS column, headed by its label, so a filled-in
# template is always read back without a missing column).

import asyncio
import io
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import PurePosixPath

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_files import FILE_MEDIA_TYPES, FileType
from app.constants.const_inward import (
    INWARD_FIELDS,
    INWARD_NO_FILE,
    INWARD_NOT_FOUND,
    TEMPLATE_COLUMN_PADDING,
    TEMPLATE_FILE_NAME,
    TEMPLATE_MIN_COLUMN_WIDTH,
    TEMPLATE_SHEET_TITLE,
)
from app.core.database import transaction
from app.core.errors.domain import ResourceNotFound
from app.core.response.factory import FileDownload, FileStream
from app.pkg.excel.xlsx_writer import SheetColumn, SheetLayout, XlsxWriter
from app.repositories.repo_inwards import InwardRepositoryInf
from app.services.service_uploads import StoredDownload, UploadServiceInf


@dataclass(frozen=True)
class InwardFileServiceDependencies:
    session: AsyncSession
    inwards: InwardRepositoryInf
    uploads: UploadServiceInf


class InwardFileServiceInf(ABC):
    @abstractmethod
    async def originalFile(self, inwardId: int) -> FileStream: ...

    @abstractmethod
    async def template(self) -> FileDownload: ...


class InwardFileService(InwardFileServiceInf):
    def __init__(self, deps: InwardFileServiceDependencies) -> None:
        self.session = deps.session
        self.inwards = deps.inwards
        self.uploads = deps.uploads

    # The file the inward was received from, under its original name. Raises
    # ResourceNotFound (no inward, no file, or the file no longer stored) and
    # ServiceUnavailable (storage failed).
    async def originalFile(self, inwardId: int) -> FileStream:
        async with transaction(self.session):
            inward = await self.inwards.get(inwardId)
        if inward is None:
            raise ResourceNotFound(INWARD_NOT_FOUND)
        if inward.sourceFileKey is None:
            raise ResourceNotFound(INWARD_NO_FILE)
        name = inward.sourceFileName or PurePosixPath(inward.sourceFileKey).name
        return await self.uploads.open(StoredDownload(key=inward.sourceFileKey, fileName=name))

    async def template(self) -> FileDownload:
        content = await asyncio.to_thread(templateBytes)
        return FileDownload(
            content=content,
            fileName=TEMPLATE_FILE_NAME,
            mediaType=FILE_MEDIA_TYPES[FileType.XLSX.value],
        )


# The template workbook: the header row only.
def templateBytes() -> bytes:
    columns = tuple(
        SheetColumn(
            header=rule.label,
            width=max(TEMPLATE_MIN_COLUMN_WIDTH, len(rule.label) + TEMPLATE_COLUMN_PADDING),
        )
        for rule in INWARD_FIELDS
    )
    writer = XlsxWriter(SheetLayout(title=TEMPLATE_SHEET_TITLE, columns=columns))
    target = io.BytesIO()
    writer.save(target)
    return target.getvalue()
