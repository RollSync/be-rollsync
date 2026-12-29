# File storage, picked by FILE_STORE: an S3 bucket (S3_BUCKET, S3_PREFIX) or a
# folder on this machine (LOCAL_FILES_DIR). Built once per process: the API
# keeps it on app.state, the worker builds its own. Also the kit and upload
# service every area that stores files builds from.

from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from fastapi import Depends, Request

from app.constants.const_aws import S3_SERVICE
from app.constants.const_files import (
    BYTES_PER_MB,
    FILE_HEAD_BYTES,
    S3_MAX_CONCURRENCY,
    S3_PART_BYTES,
    UPLOAD_CHUNK_BYTES,
)
from app.core.config import Settings
from app.core.logs import getLogger
from app.dependencies.deps_aws import buildAwsClient
from app.dependencies.deps_common import AppSettings
from app.pkg.files.file_inspector import FileInspector, InspectorLimits
from app.pkg.files.file_store import FileStore
from app.pkg.files.local_file_store import LocalFileStore
from app.pkg.files.s3_file_store import S3FileStore, S3Options
from app.services.service_uploads import (
    UploadService,
    UploadServiceDependencies,
    UploadServiceInf,
)


def buildFileStore(settings: Settings) -> FileStore:
    if settings.fileStore == "s3":
        options = S3Options(
            bucket=settings.s3Bucket or "",
            prefix=settings.s3Prefix,
            chunkBytes=S3_PART_BYTES,
            maxConcurrency=S3_MAX_CONCURRENCY,
        )
        return S3FileStore(buildAwsClient(settings, S3_SERVICE), options)
    return LocalFileStore(Path(settings.localFilesDir), UPLOAD_CHUNK_BYTES)


# The API's file store, made by createApp.
def getFileStore(request: Request) -> FileStore:
    fileStore: FileStore = request.app.state.fileStore
    return fileStore


# What file work needs besides the database session: the config and where files go.
@dataclass(frozen=True)
class FileKit:
    settings: Settings
    fileStore: FileStore


def getFileKit(
    settings: AppSettings, fileStore: Annotated[FileStore, Depends(getFileStore)]
) -> FileKit:
    return FileKit(settings=settings, fileStore=fileStore)


KitDep = Annotated[FileKit, Depends(getFileKit)]


def buildUploadService(kit: FileKit) -> UploadServiceInf:
    maxMb = kit.settings.maxUploadMb
    inspector = FileInspector(
        InspectorLimits(
            maxBytes=maxMb * BYTES_PER_MB, chunkBytes=UPLOAD_CHUNK_BYTES, headBytes=FILE_HEAD_BYTES
        )
    )
    return UploadService(
        UploadServiceDependencies(
            fileStore=kit.fileStore,
            inspector=inspector,
            maxUploadMb=maxMb,
            logger=getLogger("app.uploads"),
        )
    )
