from datetime import UTC, datetime, timedelta

import pyotp
import pytest
from cryptography.exceptions import InvalidTag

from app.pkg.mfa.recovery_codes import RecoveryCodes
from app.pkg.mfa.secret_box import AesGcmSecretBox
from app.pkg.mfa.totp import TotpCodes

NOW = datetime(2026, 12, 20, 10, 0, 15, tzinfo=UTC)
TOTP = TotpCodes(issuer="RollSync", validWindow=1)


@pytest.mark.parametrize(
    ("offsetSeconds", "matches"), [(0, True), (-30, True), (30, True), (-60, False), (60, False)]
)
def testCodesMatchWithinOneStep(offsetSeconds: int, matches: bool) -> None:
    secret = TOTP.newSecret()
    code = pyotp.TOTP(secret).at(NOW + timedelta(seconds=offsetSeconds))
    step = TOTP.matchStep(secret, code, NOW)
    assert (step is not None) is matches
    if matches:
        assert step == pyotp.TOTP(secret).timecode(NOW + timedelta(seconds=offsetSeconds))


def testWrongCodeMatchesNoStep() -> None:
    secret = TOTP.newSecret()
    wrong = str((int(pyotp.TOTP(secret).at(NOW)) + 1) % 1_000_000).zfill(6)
    assert TOTP.matchStep(secret, wrong, NOW) is None


def testProvisioningUriNamesTheIssuerAndAccount() -> None:
    uri = TOTP.provisioningUri(TOTP.newSecret(), "a@b.com")
    assert uri.startswith("otpauth://totp/RollSync:a%40b.com?") and "issuer=RollSync" in uri


def testSecretBoxRoundTripsAndUsesAFreshNonce() -> None:
    box = AesGcmSecretBox(bytes(range(32)))
    first, second = box.seal(b"secret"), box.seal(b"secret")
    assert first != second
    assert box.open(first) == b"secret"


def testSecretBoxRefusesChangedDataOrAnotherKey() -> None:
    sealed = AesGcmSecretBox(bytes(32)).seal(b"secret")
    with pytest.raises(InvalidTag):
        AesGcmSecretBox(bytes(32)).open(sealed[:-1] + bytes([sealed[-1] ^ 1]))
    with pytest.raises(InvalidTag):
        AesGcmSecretBox(bytes([1] * 32)).open(sealed)


def testRecoveryCodesAreDistinctAndReadable() -> None:
    codes = RecoveryCodes(b"k" * 32).generate(10)
    assert len(set(codes)) == 10
    assert all(len(code) == 11 and code[5] == "-" for code in codes)
    assert not any(character in "".join(codes) for character in "01ilo")


def testRecoveryCodeHashIgnoresCaseSpacesAndDashes() -> None:
    recovery = RecoveryCodes(b"k" * 32)
    assert (
        recovery.hash("abcde-fghjk")
        == recovery.hash(" ABCDE FGHJK ")
        == recovery.hash("abcdefghjk")
    )
    assert recovery.hash("abcde-fghjk") != RecoveryCodes(b"x" * 32).hash("abcde-fghjk")
    assert len(recovery.hash("abcde-fghjk")) == 32
