# Encrypts 2FA secrets with AES-256-GCM, so a copy of the database alone can't
# produce codes. The stored value is the 12-byte nonce followed by the ciphertext.

import os
from abc import ABC, abstractmethod

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

NONCE_BYTES = 12


class SecretBoxInf(ABC):
    @abstractmethod
    def seal(self, plaintext: bytes) -> bytes: ...

    @abstractmethod
    def open(self, sealed: bytes) -> bytes: ...


class AesGcmSecretBox(SecretBoxInf):
    def __init__(self, key: bytes) -> None:
        self.aesgcm = AESGCM(key)

    def seal(self, plaintext: bytes) -> bytes:
        nonce = os.urandom(NONCE_BYTES)
        return nonce + self.aesgcm.encrypt(nonce, plaintext, None)

    # Raises cryptography's InvalidTag when the value was changed or the key is wrong.
    def open(self, sealed: bytes) -> bytes:
        return self.aesgcm.decrypt(sealed[:NONCE_BYTES], sealed[NONCE_BYTES:], None)
