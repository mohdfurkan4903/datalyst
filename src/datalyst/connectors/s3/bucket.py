"""Lists and fetches the files of a bucket on Amazon S3, or any storage that
speaks the same language: Cloudflare R2, MinIO, Backblaze B2, Google Cloud Storage."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Self

from datalyst.connectors.s3.bucket_errors import explain_failures
from datalyst.core.connection import S3Bucket, S3SignIn
from datalyst.core.exceptions import ConfigurationError

MOST_LISTED = 100_000  # of any kind, on the way to those that can be read
CHUNK_BYTES = 1024 * 1024


@dataclass(frozen=True)
class RemoteFile:
    key: str
    version: str  # changes whenever the content does
    size: int


class BucketClient:
    def __init__(self, bucket: S3Bucket) -> None:
        self._bucket = bucket
        self._client = _connect(bucket)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self._client.close()

    def files(self) -> list[RemoteFile]:
        """All files in the folder and the folders in it, without empty ones."""
        found: list[RemoteFile] = []
        pages = self._client.get_paginator("list_objects_v2")
        with explain_failures(self._bucket):
            for page in pages.paginate(
                Bucket=self._bucket.bucket, Prefix=self._bucket.folder
            ):
                found += _files_on_page(page)
                if len(found) > MOST_LISTED:
                    raise ConfigurationError(
                        f"There are more than {MOST_LISTED:,} files here. Choose a "
                        "folder in the bucket."
                    )
        return found

    def fetch(self, file: RemoteFile, target: Path) -> None:
        """Saves the file, as it was when it was listed."""
        with explain_failures(self._bucket, file.key), target.open("wb") as out:
            answer = self._client.get_object(
                Bucket=self._bucket.bucket, Key=file.key, IfMatch=file.version
            )
            for chunk in answer["Body"].iter_chunks(CHUNK_BYTES):
                out.write(chunk)


def _files_on_page(page: dict[str, Any]) -> list[RemoteFile]:
    return [
        RemoteFile(entry["Key"], entry["ETag"].strip('"'), entry["Size"])
        for entry in page.get("Contents", [])
        if entry["Size"] and not entry["Key"].endswith("/")
    ]


def _connect(bucket: S3Bucket) -> Any:
    try:
        import boto3
        from botocore import UNSIGNED
        from botocore.config import Config
    except ImportError as e:
        raise ConfigurationError(
            "S3 needs the boto3 package. Install Datalyst with the 'aws' extra."
        ) from e
    options: dict[str, Any] = {}
    if bucket.sign_in == S3SignIn.NONE:
        options["signature_version"] = UNSIGNED
    if bucket.endpoint:
        # The bucket in the path works everywhere, also without DNS for it.
        options["s3"] = {"addressing_style": "path"}
    with explain_failures(bucket):
        return boto3.session.Session().client(
            "s3",
            region_name=_region(bucket),
            endpoint_url=bucket.endpoint,
            config=Config(
                connect_timeout=10,
                read_timeout=60,
                retries={"mode": "standard", "max_attempts": 4},
                # Not every storage knows Amazon's newer checksums.
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
                **options,
            ),
            **_access_keys(bucket),
        )


def _region(bucket: S3Bucket) -> str:
    if bucket.region:
        return bucket.region
    # Amazon tells the right one when this is not it.
    return "auto" if bucket.endpoint else "us-east-1"


def _access_keys(bucket: S3Bucket) -> dict[str, str | None]:
    """None for the other ways to sign in: boto3 then looks for the server's own."""
    if bucket.sign_in != S3SignIn.KEYS:
        return {}
    return {
        "aws_access_key_id": bucket.access_key,
        "aws_secret_access_key": bucket.secret_key,
    }
