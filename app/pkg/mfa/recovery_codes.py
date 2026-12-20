# Single-use recovery codes: generated once, shown once, stored only as
# HMAC-SHA256 with a server key. The codes are long and random, so a keyed
# hash is as safe as bcrypt here and lets the database look a code up directly.

import hashlib
import hmac
import secrets
from abc import ABC, abstractmethod

ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
GROUP_LENGTH = 5
GROUPS = 2


class RecoveryCodesInf(ABC):
    @abstractmethod
    def generate(self, count: int) -> list[str]: ...

    @abstractmethod
    def hash(self, code: str) -> bytes: ...


class RecoveryCodes(RecoveryCodesInf):
    def __init__(self, hmacKey: bytes) -> None:
        self.hmacKey = hmacKey

    # Codes like "k7m2p-q9xr4": no 0/o, 1/l or i, so they read well on paper.
    def generate(self, count: int) -> list[str]:
        return ["-".join(self.group() for _ in range(GROUPS)) for _ in range(count)]

    # The stored form of a code. Case, spaces and dashes typed by the user don't matter.
    def hash(self, code: str) -> bytes:
        normalized = "".join(code.lower().split()).replace("-", "")
        return hmac.new(self.hmacKey, normalized.encode(), hashlib.sha256).digest()

    def group(self) -> str:
        return "".join(secrets.choice(ALPHABET) for _ in range(GROUP_LENGTH))
