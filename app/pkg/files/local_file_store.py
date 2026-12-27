# Files in a folder on this machine (on-prem and local development). A file is
# written next to its final name first and renamed into place in one step, so a
# crash mid-write never leaves half a file under the real name.

import asyncio
import os
import shutil
import uuid
from pathlib import Path
from typing import BinaryIO

from app.pkg.files.file_store import (
    BlockingStoredFile,
    FileNotStored,
    FileStore,
    FileStoreError,
    StoredFile,
)

PARTIAL_SUFFIX = ".part"


class LocalFileStore(FileStore):
    # root is the folder every key is inside; chunkBytes is how much is copied at a time.
    def __init__(self, root: Path, chunkBytes: int) -> None:
        self.root = root.resolve()
        self.chunkBytes = chunkBytes

    async def put(self, key: str, source: BinaryIO) -> None:
        await asyncio.to_thread(self.write, self.pathOf(key), source)

    async def delete(self, key: str) -> None:
        path = self.pathOf(key)
        try:
            await asyncio.to_thread(path.unlink, missing_ok=True)
        except OSError as err:
            raise FileStoreError(f"Could not delete {key}: {err}") from err

    async def open(self, key: str) -> StoredFile:
        path = self.pathOf(key)
        try:
            handle = await asyncio.to_thread(path.open, "rb")
        except FileNotFoundError as err:
            raise FileNotStored(f"{key} is not stored") from err
        except OSError as err:
            raise FileStoreError(f"Could not open {key}: {err}") from err
        return BlockingStoredFile(handle, self.chunkBytes)

    def write(self, path: Path, source: BinaryIO) -> None:
        partial = path.with_name(f".{path.name}.{uuid.uuid4().hex}{PARTIAL_SUFFIX}")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with partial.open("wb") as target:
                shutil.copyfileobj(source, target, self.chunkBytes)
                target.flush()
                os.fsync(target.fileno())
            os.replace(partial, path)
        except OSError as err:
            partial.unlink(missing_ok=True)
            raise FileStoreError(f"Could not save {path.name}: {err}") from err

    # The file's path inside root. Raises FileStoreError for a key that would
    # point outside it ("../", an absolute path).
    def pathOf(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root) or path == self.root:
            raise FileStoreError(f"Unsafe storage key: {key}")
        return path
