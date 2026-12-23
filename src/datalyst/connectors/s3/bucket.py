"""Lists and fetches the files of a bucket on Amazon S3, or any storage that
speaks the same language: Cloudflare R2, MinIO, Backblaze B2, Google Cloud Storage."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Self

from datalyst.connectors.connection import S3Bucket, S3SignIn
from datalyst.core.exceptions import ConfigurationError

MOST_FILES = 5000
MOST_LISTED = 100_000  # of any kind, on the way to those that can be read


@dataclass(frozen=True)
class RemoteFile:
    key: str
    version: str  # changes whenever the content does
    size: int


class BucketClient:
    def __init__(self, bucket: S3Bucket) -> None:
        try:
            import boto3
            from botocore import UNSIGNED
            from botocore.config import Config
        except ImportError as e:
            raise ConfigurationError(
                "S3 needs the boto3 package. Install Datalyst with the 'aws' extra."
            ) from e
        self._bucket = bucket
        options: dict[str, Any] = {}
        if bucket.sign_in == S3SignIn.NONE:
            options["signature_version"] = UNSIGNED
        if bucket.endpoint:
            # The bucket in the path works everywhere, also without DNS for it.
            options["s3"] = {"addressing_style": "path"}
        keys: dict[str, Any] = {}
        if bucket.sign_in == S3SignIn.KEYS:
            keys = {
                "aws_access_key_id": bucket.access_key,
                "aws_secret_access_key": bucket.secret_key,
            }
        with self._explained():
            self._client = boto3.session.Session().client(
                "s3",
                region_name=bucket.region
                or ("auto" if bucket.endpoint else None)
                # Amazon tells the right one when this is not it.
                or "us-east-1",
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
                **keys,
            )

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self._client.close()

    def files(self) -> list[RemoteFile]:
        """All files in the folder and the folders in it, without empty ones."""
        found: list[RemoteFile] = []
        pages = self._client.get_paginator("list_objects_v2")
        with self._explained():
            for page in pages.paginate(
                Bucket=self._bucket.bucket, Prefix=self._bucket.folder
            ):
                found += [
                    RemoteFile(o["Key"], o["ETag"].strip('"'), o["Size"])
                    for o in page.get("Contents", [])
                    if o["Size"] and not o["Key"].endswith("/")
                ]
                if len(found) > MOST_LISTED:
                    raise ConfigurationError(
                        f"There are more than {MOST_LISTED:,} files here. Choose a "
                        "folder in the bucket."
                    )
        return found

    def fetch(self, file: RemoteFile, target: Path) -> None:
        """Saves the file, as it was when it was listed."""
        with self._explained(file.key), target.open("wb") as out:
            answer = self._client.get_object(
                Bucket=self._bucket.bucket, Key=file.key, IfMatch=file.version
            )
            for chunk in answer["Body"].iter_chunks(1024 * 1024):
                out.write(chunk)

    @contextmanager
    def _explained(self, key: str | None = None) -> Iterator[None]:
        from botocore.exceptions import (
            BotoCoreError,
            ClientError,
            ConnectTimeoutError,
            EndpointConnectionError,
            NoCredentialsError,
        )

        try:
            yield
        except ClientError as e:
            raise ConfigurationError(self._why(e, key)) from e
        except NoCredentialsError as e:
            raise ConfigurationError(
                "This server has no AWS sign-in of its own. Give it an IAM role, or "
                "enter an access key."
            ) from e
        except (EndpointConnectionError, ConnectTimeoutError) as e:
            raise ConfigurationError(
                f"{self._bucket.endpoint or 'Amazon S3'} can't be reached from this "
                "server. Check the address and the network."
            ) from e
        except (BotoCoreError, ValueError) as e:
            raise ConfigurationError(f"The bucket could not be read: {e}") from e

    def _why(self, error: Any, key: str | None) -> str:
        code = str(error.response.get("Error", {}).get("Code", ""))
        name = self._bucket.bucket
        if code == "NoSuchBucket":
            return f"There is no bucket called '{name}' there."
        if code in ("InvalidAccessKeyId", "InvalidToken", "ExpiredToken"):
            return "The access key is not known there, or no longer valid."
        if code in ("SignatureDoesNotMatch", "AuthorizationHeaderMalformed"):
            return "The secret key does not belong to this access key."
        if code in ("PreconditionFailed", "NoSuchKey", "412", "404") and key:
            return f"'{key}' changed while it was read. It is fetched again next time."
        if code == "InvalidObjectState":
            return f"'{key}' is archived. Restore it in S3 first."
        if code in ("AccessDenied", "403", "AllAccessDisabled", "Unauthorized"):
            what = f"'{key}'" if key else f"the bucket '{name}'"
            need = "s3:GetObject" if key else "s3:ListBucket"
            return f"No permission to read {what}. The sign-in needs {need}."
        if code in ("SlowDown", "ServiceUnavailable", "InternalError", "503"):
            return "The storage is busy. Try again in a moment."
        if code in ("PermanentRedirect", "301"):
            return f"The bucket '{name}' is in another region. Enter its region."
        return f"The storage refused: {code or error}"
