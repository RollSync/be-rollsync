# Taking in an uploaded file, for any area that receives one: its type from the
# name, its size and SHA-256 read a chunk at a time (never held whole), its
# first bytes checked against the type, and a fresh storage key. Storing and
# removing go through the FileStore (S3 or a local folder, from config).

import asyncio
import re
import secrets
from abc import ABC, abstractmethod
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import BinaryIO

from app.constants.const_files import (
    DEFAULT_FILE_STEM,
    DEFAULT_MEDIA_TYPE,
    FILE_FIELD,
    FILE_MEDIA_TYPES,
    FILE_NAME_MAX_LENGTH,
    FILE_NOT_STORED,
    FILE_READ_FAILED,
    FILE_SIGNATURES,
    NUL_BYTE,
    STORAGE_KEY_FORMAT,
    STORAGE_TOKEN_BYTES,
    UPLOAD_EMPTY,
    UPLOAD_NOT_MATCHING,
    UPLOAD_STORE_FAILED,
    UPLOAD_WRONG_TYPE,
    FileType,
)
from app.core.errors.domain import ResourceNotFound, ValidationError
from app.core.errors.http import FileTooLarge, ServiceUnavailable
from app.core.logs import AppLogger
from app.core.response.factory import FileStream
from app.pkg.files.file_inspector import FileInspector, FileTooBig
from app.pkg.files.file_store import FileNotStored, FileStore, FileStoreError
from app.pkg.utils.text import orList
from app.pkg.utils.time import nowUtc

# Path separators of any system and control characters, dropped from a file name.
NAME_PATH_SEPARATORS = re.compile(r"[\\/]")
NAME_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f]")


# A file as the request delivered it: the name on the user's computer (if
# sent) and the file itself, positioned anywhere.
@dataclass(frozen=True)
class UploadedFile:
    name: str | None
    source: BinaryIO


# What an area accepts: the kinds of file, and the storage folder they go in.
@dataclass(frozen=True)
class UploadKind:
    folder: str
    fileTypes: tuple[FileType, ...]


# An upload that passed the checks, and where it will be stored.
@dataclass(frozen=True)
class CheckedUpload:
    fileType: FileType
    name: str
    sizeBytes: int
    sha256: str
    key: str


@dataclass(frozen=True)
class UploadServiceDependencies:
    fileStore: FileStore
    inspector: FileInspector
    maxUploadMb: int
    logger: AppLogger


# A stored file to send back: its storage key and the name it is saved under.
@dataclass(frozen=True)
class StoredDownload:
    key: str
    fileName: str


class UploadServiceInf(ABC):
    @abstractmethod
    async def check(self, upload: UploadedFile, kind: UploadKind) -> CheckedUpload: ...

    @abstractmethod
    async def store(self, key: str, source: BinaryIO) -> None: ...

    @abstractmethod
    async def remove(self, key: str) -> bool: ...

    @abstractmethod
    async def open(self, download: StoredDownload) -> FileStream: ...

    @abstractmethod
    async def readSmall(self, key: str) -> bytes | None: ...


class UploadService(UploadServiceInf):
    def __init__(self, deps: UploadServiceDependencies) -> None:
        self.fileStore = deps.fileStore
        self.inspector = deps.inspector
        self.maxUploadMb = deps.maxUploadMb
        self.logger = deps.logger

    # Raises ValidationError (wrong type, empty, content not matching the
    # type) and FileTooLarge (over MAX_UPLOAD_MB).
    async def check(self, upload: UploadedFile, kind: UploadKind) -> CheckedUpload:
        fileType = fileTypeOf(upload.name, kind.fileTypes)
        try:
            facts = await asyncio.to_thread(self.inspector.inspect, upload.source)
        except FileTooBig as err:
            raise FileTooLarge.overLimit(self.maxUploadMb) from err
        if facts.sizeBytes == 0:
            raise fileProblem(UPLOAD_EMPTY)
        if not contentMatches(fileType, facts.head):
            raise fileProblem(UPLOAD_NOT_MATCHING.format(fileType=fileType.value))
        return CheckedUpload(
            fileType=fileType,
            name=cleanFileName(upload.name, fileType),
            sizeBytes=facts.sizeBytes,
            sha256=facts.sha256,
            key=storageKey(kind.folder, fileType),
        )

    # Save the whole file under key. Raises ServiceUnavailable when storage fails.
    async def store(self, key: str, source: BinaryIO) -> None:
        source.seek(0)
        try:
            await self.fileStore.put(key, source)
        except FileStoreError as err:
            self.logger.error("file store failed", key=key, error=str(err))
            raise ServiceUnavailable(UPLOAD_STORE_FAILED) from err

    # Remove a stored file whose record is already gone (no error when the file
    # isn't there). False when storage failed: the file is left behind and the
    # failure logged, since the action that removed the record has succeeded.
    async def remove(self, key: str) -> bool:
        try:
            await self.fileStore.delete(key)
        except FileStoreError as err:
            self.logger.warning("file left behind", key=key, error=str(err))
            return False
        return True

    # The stored file, ready to send under its name, typed by the key's
    # extension. Raises ResourceNotFound when it isn't in storage any more and
    # ServiceUnavailable when storage fails.
    async def open(self, download: StoredDownload) -> FileStream:
        try:
            stored = await self.fileStore.open(download.key)
        except FileNotStored as err:
            self.logger.warning("stored file missing", key=download.key)
            raise ResourceNotFound(FILE_NOT_STORED) from err
        except FileStoreError as err:
            self.logger.error("file store failed", key=download.key, error=str(err))
            raise ServiceUnavailable(FILE_READ_FAILED) from err
        suffix = PurePosixPath(download.key).suffix.lower()
        mediaType = FILE_MEDIA_TYPES.get(suffix, DEFAULT_MEDIA_TYPE)
        return FileStream(chunks=stored.chunks(), fileName=download.fileName, mediaType=mediaType)

    # A small stored file (a logo) read whole, or None when it isn't stored.
    # Raises ServiceUnavailable when storage fails.
    async def readSmall(self, key: str) -> bytes | None:
        try:
            stored = await self.fileStore.open(key)
        except FileNotStored:
            return None
        except FileStoreError as err:
            self.logger.error("file store failed", key=key, error=str(err))
            raise ServiceUnavailable(FILE_READ_FAILED) from err
        return b"".join([chunk async for chunk in stored.chunks()])


# A problem with the uploaded file itself, reported against the file field
# so the screen shows it under the file.
def fileProblem(message: str) -> ValidationError:
    return ValidationError.ofField(FILE_FIELD, message)


# The file's type from its extension. Raises ValidationError when it isn't one
# of the accepted types.
def fileTypeOf(name: str | None, accepted: Collection[FileType]) -> FileType:
    extension = PurePosixPath(baseName(name or "")).suffix.lower()
    for fileType in accepted:
        if fileType.value == extension:
            return fileType
    choices = orList([fileType.value for fileType in accepted])
    raise fileProblem(UPLOAD_WRONG_TYPE.format(fileTypes=choices))


# A file starts with its kind's signature (an .xlsx like every zip file); a
# CSV file has no NUL bytes.
def contentMatches(fileType: FileType, head: bytes) -> bool:
    signature = FILE_SIGNATURES.get(fileType)
    if signature is not None:
        return head.startswith(signature)
    return NUL_BYTE not in head


# The name to show back: no folders or control characters, at most
# FILE_NAME_MAX_LENGTH long, keeping its extension.
def cleanFileName(name: str | None, fileType: FileType) -> str:
    cleaned = NAME_CONTROL_CHARACTERS.sub("", baseName(name or "")).strip()
    stem = cleaned[: -len(fileType.value)] if cleaned.lower().endswith(fileType.value) else cleaned
    stem = stem.strip()[: FILE_NAME_MAX_LENGTH - len(fileType.value)] or DEFAULT_FILE_STEM
    return f"{stem}{fileType.value}"


def baseName(name: str) -> str:
    return NAME_PATH_SEPARATORS.split(name)[-1]


# <folder>/<year>/<month>/<random><extension>: unguessable, and never the user's name.
def storageKey(folder: str, fileType: FileType) -> str:
    now = nowUtc()
    return STORAGE_KEY_FORMAT.format(
        folder=folder,
        year=now.year,
        month=now.month,
        token=secrets.token_hex(STORAGE_TOKEN_BYTES),
        extension=fileType.value,
    )
