# Settings: the only place environment variables are read. Field names are
# camelCase; each one is read from the matching UPPER_SNAKE env var
# (databaseUrl <- DATABASE_URL). The app refuses to start when a required
# secret is missing or a value is unsafe for the environment, so a broken
# deploy fails at once instead of half-working.

import base64
import binascii
from functools import lru_cache
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic.alias_generators import to_snake
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.constants.const_auth import AES_KEY_BYTES, RECOVERY_CODE_KEY_MIN_LENGTH

Environment = Literal["local", "test", "staging", "production"]

ASYNCPG_URL_PREFIX = "postgresql+asyncpg://"


# Every setting of the API and the worker, read from the environment or .env.
class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        alias_generator=to_snake,
        populate_by_name=True,
    )

    env: Environment = "local"
    logLevel: str = "INFO"
    logFormat: Literal["json", "console"] = "json"
    timezone: str = "Asia/Kolkata"
    publicUrl: str
    corsOrigins: list[str] = []

    databaseUrl: str
    migrationDatabaseUrl: str | None = None
    dbPoolSize: int = 5
    dbMaxOverflow: int = 5

    sessionCookieName: str = "rs_session"
    sessionCookieSecure: bool = True
    sessionIdleHours: int = 12
    sessionMaxDays: int = 7

    mfaEncryptionKey: SecretStr
    recoveryCodeHmacKey: SecretStr

    openrouterApiKey: SecretStr
    openrouterBaseUrl: str = "https://openrouter.ai/api/v1"
    ocrModel: str = "@preset/rollsync-ocr"

    # Where uploaded files are kept: an S3 bucket (with an optional folder in it)
    # or a folder on this machine. Nothing in the code names a bucket or path.
    fileStore: Literal["s3", "local"] = "local"
    # Named by hand: the generator would read S_3_BUCKET instead of S3_BUCKET.
    s3Bucket: str | None = Field(default=None, alias="s3_bucket")
    s3Prefix: str = Field(default="", alias="s3_prefix")
    localFilesDir: str = "var/files"
    awsRegion: str = "ap-south-1"
    # Local development only: send AWS calls to LocalStack instead of AWS.
    awsEndpointUrl: str | None = None
    # Static AWS keys, set together or not at all. Left unset, boto3 finds
    # credentials itself (the server's IAM role, AWS_* env vars, ~/.aws).
    # Read here because .env is not exported to the process, so boto3 alone
    # would never see keys written there.
    awsAccessKeyId: str | None = None
    awsSecretAccessKey: SecretStr | None = None

    # Uploads and files read into the app (receiving stock): the biggest file,
    # the most rows, the rows saved per batch (what is held in memory at once),
    # and how long an unconfirmed draft is kept.
    # (the ceiling of 100 is also deploy/Caddyfile's outer body limit: change both together)
    maxUploadMb: int = Field(default=15, gt=0, le=100)
    importMaxRows: int = Field(default=5000, gt=0, le=50000)
    importBatchRows: int = Field(default=500, gt=0, le=5000)
    importDraftRetentionHours: int = Field(default=24, gt=0, le=720)
    # Excel downloads (the master list): rows read from the database and
    # written per batch, so a download of every roll holds one batch in memory.
    exportBatchRows: int = Field(default=2000, gt=0, le=20000)

    mailer: Literal["ses", "smtp", "fake"] = "fake"
    smtpHost: str | None = None
    smtpPort: int = 587
    smtpUsername: str | None = None
    smtpPassword: SecretStr | None = None
    smtpStarttls: bool = True
    sentryDsn: str | None = None

    # An optional setting left blank in .env (KEY=) counts as not set.
    @field_validator(
        "migrationDatabaseUrl",
        "s3Bucket",
        "awsEndpointUrl",
        "awsAccessKeyId",
        "awsSecretAccessKey",
        "smtpHost",
        "smtpUsername",
        "smtpPassword",
        "sentryDsn",
        mode="before",
    )
    @classmethod
    def blankToNone(cls, value: object) -> object:
        return None if value == "" else value

    # Both database URLs must use the asyncpg driver.
    @field_validator("databaseUrl", "migrationDatabaseUrl")
    @classmethod
    def checkAsyncpgUrl(cls, value: str | None) -> str | None:
        if value is not None and not value.startswith(ASYNCPG_URL_PREFIX):
            raise ValueError(f"must start with {ASYNCPG_URL_PREFIX}")
        return value

    # The 2FA key must be base64 of exactly 32 bytes (AES-256).
    @field_validator("mfaEncryptionKey")
    @classmethod
    def checkAesKey(cls, value: SecretStr) -> SecretStr:
        try:
            raw = base64.b64decode(value.get_secret_value(), validate=True)
        except binascii.Error as err:
            raise ValueError("must be base64") from err
        if len(raw) != AES_KEY_BYTES:
            raise ValueError(f"must decode to {AES_KEY_BYTES} bytes")
        return value

    @field_validator("recoveryCodeHmacKey")
    @classmethod
    def checkHmacKey(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < RECOVERY_CODE_KEY_MIN_LENGTH:
            raise ValueError(f"must be at least {RECOVERY_CODE_KEY_MIN_LENGTH} characters")
        return value

    # Settings that only make sense together, and the rules staging and
    # production must meet.
    @model_validator(mode="after")
    def checkConsistent(self) -> Self:
        if self.fileStore == "s3" and not self.s3Bucket:
            raise ValueError("FILE_STORE=s3 needs S3_BUCKET")
        if (self.awsAccessKeyId is None) != (self.awsSecretAccessKey is None):
            raise ValueError("AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY go together")
        if self.importBatchRows > self.importMaxRows:
            raise ValueError("IMPORT_BATCH_ROWS can't be more than IMPORT_MAX_ROWS")
        if self.mailer == "smtp" and not self.smtpHost:
            raise ValueError("MAILER=smtp needs SMTP_HOST")
        if self.isDeployed:
            self.checkDeployable()
        return self

    # Refuse settings that are fine locally but unsafe once deployed.
    def checkDeployable(self) -> None:
        if self.mailer == "fake":
            raise ValueError(f"MAILER=fake is not allowed in {self.env}")
        if self.corsOrigins:
            raise ValueError(f"CORS_ORIGINS must be empty in {self.env}")
        if not self.sessionCookieSecure:
            raise ValueError(f"SESSION_COOKIE_SECURE must be true in {self.env}")
        if not self.publicUrl.startswith("https://"):
            raise ValueError(f"PUBLIC_URL must be https in {self.env}")
        if self.awsEndpointUrl:
            raise ValueError(f"AWS_ENDPOINT_URL is for local development, not {self.env}")

    @property
    def isDeployed(self) -> bool:
        return self.env in ("staging", "production")

    # Origins allowed to send requests that change data.
    @property
    def allowedOrigins(self) -> frozenset[str]:
        parts = urlsplit(self.publicUrl)
        return frozenset({f"{parts.scheme}://{parts.netloc}", *self.corsOrigins})


# The settings of this process, read once.
@lru_cache
def getSettings() -> Settings:
    return Settings()
