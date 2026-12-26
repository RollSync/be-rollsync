# Where uploaded files are kept: one interface, with a folder on disk
# (LocalFileStore) and an S3 bucket (S3FileStore) behind it. Callers pass an
# open file and never hold a whole file in memory.

import asyncio
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import BinaryIO, Protocol


# Storage could not be reached or refused the operation; nothing was changed
# that the caller relies on, so trying again later is safe.
class FileStoreError(Exception):
    pass


# The file asked for isn't in storage (never saved, or removed since).
class FileNotStored(FileStoreError):
    pass


# A stored file opened for reading. chunks() hands it out a piece at a time and
# closes it at the end; close() lets go of it when it won't be read after all.
class StoredFile(ABC):
    @abstractmethod
    def chunks(self) -> AsyncIterator[bytes]: ...

    @abstractmethod
    async def close(self) -> None: ...


# Anything read with blocking read(size) calls: an open file, an S3 body, a
# temporary file.
class BlockingSource(Protocol):
    def read(self, size: int) -> bytes: ...

    def close(self) -> None: ...


# A StoredFile over a blocking source: each read runs on a worker thread, so
# the event loop never waits on disk or network.
class BlockingStoredFile(StoredFile):
    def __init__(self, source: BlockingSource, chunkBytes: int) -> None:
        self.source = source
        self.chunkBytes = chunkBytes

    async def chunks(self) -> AsyncIterator[bytes]:
        try:
            while chunk := await asyncio.to_thread(self.source.read, self.chunkBytes):
                yield chunk
        finally:
            await self.close()

    async def close(self) -> None:
        await asyncio.to_thread(self.source.close)


class FileStore(ABC):
    # Save the file under key, replacing any file already there. source is read
    # from its current position to the end, a chunk at a time. Readers never see
    # a half-written file. Raises FileStoreError.
    @abstractmethod
    async def put(self, key: str, source: BinaryIO) -> None: ...

    # Remove the file; removing a file that isn't there is not an error.
    # Raises FileStoreError.
    @abstractmethod
    async def delete(self, key: str) -> None: ...

    # Open the file for reading, so a missing file is known before anything is
    # sent. Raises FileNotStored, or FileStoreError when storage fails.
    @abstractmethod
    async def open(self, key: str) -> StoredFile: ...
