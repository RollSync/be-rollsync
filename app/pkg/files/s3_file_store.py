# Files in an S3 bucket (AWS). boto3 is blocking, so each call runs on a worker
# thread. Uploads go in parts of chunkBytes with at most maxConcurrency parts in
# memory at once; S3 shows an object only after its upload completes.

import asyncio
from dataclasses import dataclass
from typing import Any, BinaryIO

from boto3.s3.transfer import TransferConfig
from botocore.exceptions import BotoCoreError, ClientError

from app.pkg.files.file_store import (
    BlockingStoredFile,
    FileNotStored,
    FileStore,
    FileStoreError,
    StoredFile,
)

KEY_SEPARATOR = "/"
# The error codes S3 answers with for a key that isn't there.
MISSING_CODES = frozenset({"NoSuchKey", "404"})


@dataclass(frozen=True)
class S3Options:
    bucket: str
    # a folder inside the bucket every key goes under ("" for the bucket's root)
    prefix: str
    chunkBytes: int
    maxConcurrency: int


class S3FileStore(FileStore):
    # client is a boto3 "s3" client.
    def __init__(self, client: Any, options: S3Options) -> None:
        self.client = client
        self.bucket = options.bucket
        self.prefix = options.prefix.strip(KEY_SEPARATOR)
        self.chunkBytes = options.chunkBytes
        self.transfer = TransferConfig(
            multipart_threshold=options.chunkBytes,
            multipart_chunksize=options.chunkBytes,
            max_concurrency=options.maxConcurrency,
        )

    async def put(self, key: str, source: BinaryIO) -> None:
        try:
            await asyncio.to_thread(
                self.client.upload_fileobj,
                source,
                self.bucket,
                self.objectKey(key),
                Config=self.transfer,
            )
        except (BotoCoreError, ClientError) as err:
            raise FileStoreError(f"S3 upload of {key} failed: {err}") from err

    async def delete(self, key: str) -> None:
        try:
            await asyncio.to_thread(
                self.client.delete_object, Bucket=self.bucket, Key=self.objectKey(key)
            )
        except (BotoCoreError, ClientError) as err:
            raise FileStoreError(f"S3 delete of {key} failed: {err}") from err

    async def open(self, key: str) -> StoredFile:
        try:
            found = await asyncio.to_thread(
                self.client.get_object, Bucket=self.bucket, Key=self.objectKey(key)
            )
        except ClientError as err:
            if err.response.get("Error", {}).get("Code") in MISSING_CODES:
                raise FileNotStored(f"{key} is not stored") from err
            raise FileStoreError(f"S3 download of {key} failed: {err}") from err
        except BotoCoreError as err:
            raise FileStoreError(f"S3 download of {key} failed: {err}") from err
        return BlockingStoredFile(found["Body"], self.chunkBytes)

    def objectKey(self, key: str) -> str:
        return f"{self.prefix}{KEY_SEPARATOR}{key}" if self.prefix else key
