# FILE_STORE picks the file store; nothing else in the code names one.

from pathlib import Path

from pydantic import SecretStr

from app.core.config import Settings
from app.dependencies.deps_files import buildFileStore
from app.pkg.files.local_file_store import LocalFileStore
from app.pkg.files.s3_file_store import S3FileStore


def testTheLocalStoreUsesTheConfiguredFolder(settings: Settings) -> None:
    store = buildFileStore(settings)
    assert isinstance(store, LocalFileStore)
    assert store.root == Path(settings.localFilesDir).resolve()


def testTheS3StoreUsesTheConfiguredBucketPrefixAndEndpoint(settings: Settings) -> None:
    s3 = settings.model_copy(
        update={
            "fileStore": "s3",
            "s3Bucket": "client-bucket",
            "s3Prefix": "rollsync/",
            "awsEndpointUrl": "http://localhost:4567",
        }
    )
    store = buildFileStore(s3)
    assert isinstance(store, S3FileStore)
    assert (store.bucket, store.objectKey("a.csv")) == ("client-bucket", "rollsync/a.csv")
    assert store.client.meta.endpoint_url == "http://localhost:4567"


def testConfiguredKeysAreUsedAndOtherwiseBotoFindsItsOwn(settings: Settings) -> None:
    s3 = {"fileStore": "s3", "s3Bucket": "client-bucket"}
    keyed = settings.model_copy(
        update=s3 | {"awsAccessKeyId": "AKIA123", "awsSecretAccessKey": SecretStr("hidden")}
    )
    store = buildFileStore(keyed)
    assert isinstance(store, S3FileStore)
    credentials = store.client._request_signer._credentials
    assert (credentials.access_key, credentials.secret_key) == ("AKIA123", "hidden")
    unkeyed = settings.model_copy(update=s3)
    assert unkeyed.awsAccessKeyId is None
    assert isinstance(buildFileStore(unkeyed), S3FileStore)
