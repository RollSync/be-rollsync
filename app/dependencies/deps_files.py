# File storage, picked by FILE_STORE: an S3 bucket (S3_BUCKET, S3_PREFIX) or a
# folder on this machine (LOCAL_FILES_DIR). Built once per process: the API
# keeps it on app.state, the worker builds its own.

from pathlib import Path

from fastapi import Request

from app.constants.const_aws import S3_SERVICE
from app.constants.const_files import S3_MAX_CONCURRENCY, S3_PART_BYTES, UPLOAD_CHUNK_BYTES
from app.core.config import Settings
from app.dependencies.deps_aws import buildAwsClient
from app.pkg.files.file_store import FileStore
from app.pkg.files.local_file_store import LocalFileStore
from app.pkg.files.s3_file_store import S3FileStore, S3Options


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
