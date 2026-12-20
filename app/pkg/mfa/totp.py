# Authenticator-app codes (TOTP, RFC 6238): new secrets, the QR link, and
# which 30-second step a typed code belongs to.

import hmac
from abc import ABC, abstractmethod
from datetime import datetime

import pyotp


class TotpCodesInf(ABC):
    @abstractmethod
    def newSecret(self) -> str: ...

    @abstractmethod
    def provisioningUri(self, secret: str, accountName: str) -> str: ...

    @abstractmethod
    def matchStep(self, secret: str, code: str, at: datetime) -> int | None: ...

    @abstractmethod
    def codeAt(self, secret: str, at: datetime) -> str: ...


class TotpCodes(TotpCodesInf):
    def __init__(self, issuer: str, validWindow: int) -> None:
        self.issuer = issuer
        self.validWindow = validWindow

    def newSecret(self) -> str:
        return pyotp.random_base32()

    # The otpauth:// link the app shows as a QR code.
    def provisioningUri(self, secret: str, accountName: str) -> str:
        return pyotp.TOTP(secret).provisioning_uri(name=accountName, issuer_name=self.issuer)

    # The time step the code was made for, within validWindow steps of `at`,
    # or None when it matches none. Compared in constant time.
    def matchStep(self, secret: str, code: str, at: datetime) -> int | None:
        totp = pyotp.TOTP(secret)
        current = totp.timecode(at)
        for step in range(current - self.validWindow, current + self.validWindow + 1):
            if hmac.compare_digest(totp.generate_otp(step), code):
                return step
        return None

    def codeAt(self, secret: str, at: datetime) -> str:
        return pyotp.TOTP(secret).at(at)
