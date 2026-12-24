# One way to build an AWS client, shared by file storage (S3) and email (SES):
# the region, the timeouts and retries, static keys when configured, and in
# local development the LocalStack endpoint, all from config.

from typing import Any

import boto3
from botocore.config import Config

from app.constants.const_aws import (
    AWS_CONNECT_TIMEOUT_SECONDS,
    AWS_MAX_ATTEMPTS,
    AWS_READ_TIMEOUT_SECONDS,
    AWS_RETRY_MODE,
)
from app.core.config import Settings


# A boto3 client for the service ("s3", "sesv2").
def buildAwsClient(settings: Settings, service: str) -> Any:
    config = Config(
        connect_timeout=AWS_CONNECT_TIMEOUT_SECONDS,
        read_timeout=AWS_READ_TIMEOUT_SECONDS,
        retries={"max_attempts": AWS_MAX_ATTEMPTS, "mode": AWS_RETRY_MODE},
    )
    secret = settings.awsSecretAccessKey
    # No keys means boto3's own credential chain (None is "not given").
    return boto3.client(
        service,
        region_name=settings.awsRegion,
        endpoint_url=settings.awsEndpointUrl,
        aws_access_key_id=settings.awsAccessKeyId,
        aws_secret_access_key=secret.get_secret_value() if secret else None,
        config=config,
    )
