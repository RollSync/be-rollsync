import base64
from typing import Any

import pytest

from app.core.config import Settings


# A blank optional line in .env (MIGRATION_DATABASE_URL=) means "not set".
def testBlankOptionalSettingsCountAsNotSet() -> None:
    settings = Settings(
        _env_file=None,
        publicUrl="http://localhost:5173",
        databaseUrl="postgresql+asyncpg://u:p@localhost:5432/db",
        migrationDatabaseUrl="",
        smtpPassword="",
        mfaEncryptionKey=base64.b64encode(bytes(32)).decode(),
        recoveryCodeHmacKey="test-recovery-code-key-0123456789abcdef",
        openrouterApiKey="test",
    )
    assert settings.migrationDatabaseUrl is None
    assert settings.smtpPassword is None


# Every setting is read from its UPPER_SNAKE env var, digits included (S3_BUCKET).
def testEnvVarsFillCamelCaseSettings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("S3_BUCKET", "rollsync-local")
    monkeypatch.setenv("FILE_STORE", "s3")
    monkeypatch.setenv("SMTP_STARTTLS", "false")
    settings = Settings(
        _env_file=None,
        publicUrl="http://localhost:5173",
        databaseUrl="postgresql+asyncpg://u:p@localhost:5432/db",
        mfaEncryptionKey=base64.b64encode(bytes(32)).decode(),
        recoveryCodeHmacKey="test-recovery-code-key-0123456789abcdef",
        openrouterApiKey="test",
    )
    assert (settings.s3Bucket, settings.fileStore, settings.smtpStarttls) == (
        "rollsync-local",
        "s3",
        False,
    )


def baseSettings(**values: Any) -> Settings:
    required: dict[str, Any] = {
        "publicUrl": "http://localhost:5173",
        "databaseUrl": "postgresql+asyncpg://u:p@localhost:5432/db",
        "mfaEncryptionKey": base64.b64encode(bytes(32)).decode(),
        "recoveryCodeHmacKey": "test-recovery-code-key-0123456789abcdef",
        "openrouterApiKey": "test",
    }
    return Settings(_env_file=None, **(required | values))


# Where files go and the import limits come from the env, never from code.
def testFileStorageAndImportLimitsComeFromTheEnv(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in {
        "FILE_STORE": "s3",
        "S3_BUCKET": "client-bucket",
        "S3_PREFIX": "rollsync/prod",
        "AWS_ENDPOINT_URL": "http://localhost:4567",
        "MAX_UPLOAD_MB": "20",
        "IMPORT_MAX_ROWS": "8000",
        "IMPORT_BATCH_ROWS": "250",
        "IMPORT_DRAFT_RETENTION_HOURS": "48",
    }.items():
        monkeypatch.setenv(name, value)
    settings = baseSettings()
    assert (settings.s3Bucket, settings.s3Prefix, settings.awsEndpointUrl) == (
        "client-bucket",
        "rollsync/prod",
        "http://localhost:4567",
    )
    assert (
        settings.maxUploadMb,
        settings.importMaxRows,
        settings.importBatchRows,
        settings.importDraftRetentionHours,
    ) == (20, 8000, 250, 48)


@pytest.mark.parametrize(
    "values",
    [
        {"maxUploadMb": 0},
        {"maxUploadMb": 101},
        {"importMaxRows": 0},
        {"importBatchRows": 0},
        {"importDraftRetentionHours": 0},
        {"importMaxRows": 100, "importBatchRows": 200},
        {"fileStore": "s3"},
        {"awsAccessKeyId": "AKIA123"},
        {"awsSecretAccessKey": "secret"},
    ],
)
def testBadFileAndImportSettingsAreRefused(values: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        baseSettings(**values)


def testALocalAwsEndpointIsRefusedOnceDeployed() -> None:
    deployed = {
        "env": "production",
        "publicUrl": "https://rollsync.example",
        "mailer": "ses",
        "sessionCookieSecure": True,
    }
    assert baseSettings(**deployed).awsEndpointUrl is None
    with pytest.raises(ValueError, match="AWS_ENDPOINT_URL"):
        baseSettings(**deployed, awsEndpointUrl="http://localhost:4567")
