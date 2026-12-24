# Where uploaded files are kept: one interface, with a folder on disk
# (LocalFileStore) and an S3 bucket (S3FileStore) behind it. Callers pass an
# open file and never hold a whole file in memory.

from abc import ABC, abstractmethod
from typing import BinaryIO


# Storage could not be reached or refused the operation; nothing was changed
# that the caller relies on, so trying again later is safe.
class FileStoreError(Exception):
    pass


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
