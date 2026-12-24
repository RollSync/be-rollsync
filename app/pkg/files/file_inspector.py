# Reads an uploaded file once, a chunk at a time, to learn its size, SHA-256
# and first bytes, refusing it as soon as it passes the size limit. The file is
# left positioned at its start, ready to be read again.

import hashlib
from dataclasses import dataclass
from typing import BinaryIO


@dataclass(frozen=True)
class FileFacts:
    sizeBytes: int
    sha256: str
    # the first headBytes of the file, to check what kind of file it really is
    head: bytes


@dataclass(frozen=True)
class InspectorLimits:
    maxBytes: int
    chunkBytes: int
    headBytes: int


# The file is bigger than maxBytes (it was not read past that point).
class FileTooBig(Exception):
    def __init__(self, maxBytes: int) -> None:
        super().__init__(f"File is larger than {maxBytes} bytes")
        self.maxBytes = maxBytes


class FileInspector:
    def __init__(self, limits: InspectorLimits) -> None:
        self.limits = limits

    # Raises FileTooBig.
    def inspect(self, source: BinaryIO) -> FileFacts:
        source.seek(0)
        digest = hashlib.sha256()
        head = source.read(self.limits.headBytes)
        size = len(head)
        digest.update(head)
        while chunk := source.read(self.limits.chunkBytes):
            size += len(chunk)
            if size > self.limits.maxBytes:
                raise FileTooBig(self.limits.maxBytes)
            digest.update(chunk)
        if size > self.limits.maxBytes:
            raise FileTooBig(self.limits.maxBytes)
        source.seek(0)
        return FileFacts(sizeBytes=size, sha256=digest.hexdigest(), head=head)
