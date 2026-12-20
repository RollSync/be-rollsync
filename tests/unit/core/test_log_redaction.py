import pytest

from app.constants.const_logs import LOG_REDACTED_VALUE
from app.core.logs.log_setup import RedactSecretsProcessor


@pytest.mark.parametrize(
    "key",
    [
        "password",
        "newPassword",
        "currentPassword",
        "token",
        "sessionToken",
        "secret",
        "mfaSecret",
        "code",
        "recoveryCode",
        "otp",
        "cookie",
        "Authorization",
    ],
)
def testSecretsAreBlanked(key: str) -> None:
    event = RedactSecretsProcessor()(None, "info", {"event": "x", key: "hunter2"})
    assert event[key] == LOG_REDACTED_VALUE


@pytest.mark.parametrize("key", ["event", "errorCode", "userId", "email", "path", "status"])
def testOrdinaryFieldsStay(key: str) -> None:
    event = RedactSecretsProcessor()(None, "info", {key: "value"})
    assert event[key] == "value"
