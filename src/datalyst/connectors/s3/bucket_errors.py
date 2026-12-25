"""Why a bucket can't be read, in words for the person who set it up."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from datalyst.core.connection import S3Bucket
from datalyst.core.exceptions import ConfigurationError

UNKNOWN_ACCESS_KEY = "The access key is not known there, or no longer valid."
WRONG_SECRET_KEY = "The secret key does not belong to this access key."
BUSY = "The storage is busy. Try again in a moment."
WRONG_REGION = "The bucket '{bucket}' is in another region. Enter its region."

# By the code the storage gives.
EXPLANATIONS = {
    "NoSuchBucket": "There is no bucket called '{bucket}' there.",
    "InvalidAccessKeyId": UNKNOWN_ACCESS_KEY,
    "InvalidToken": UNKNOWN_ACCESS_KEY,
    "ExpiredToken": UNKNOWN_ACCESS_KEY,
    "SignatureDoesNotMatch": WRONG_SECRET_KEY,
    "AuthorizationHeaderMalformed": WRONG_SECRET_KEY,
    "InvalidObjectState": "'{key}' is archived. Restore it in S3 first.",
    "SlowDown": BUSY,
    "ServiceUnavailable": BUSY,
    "InternalError": BUSY,
    "503": BUSY,
    "PermanentRedirect": WRONG_REGION,
    "301": WRONG_REGION,
}
NO_PERMISSION_CODES = ("AccessDenied", "403", "AllAccessDisabled", "Unauthorized")
CHANGED_FILE_CODES = ("PreconditionFailed", "NoSuchKey", "412", "404")


@contextmanager
def explain_failures(bucket: S3Bucket, key: str | None = None) -> Iterator[None]:
    """``key`` is the file that is read, if it is about one."""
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
        raise ConfigurationError(_explain_refusal(e, bucket.bucket, key)) from e
    except NoCredentialsError as e:
        raise ConfigurationError(
            "This server has no AWS sign-in of its own. Give it an IAM role, or "
            "enter an access key."
        ) from e
    except (EndpointConnectionError, ConnectTimeoutError) as e:
        raise ConfigurationError(
            f"{bucket.endpoint or 'Amazon S3'} can't be reached from this "
            "server. Check the address and the network."
        ) from e
    except (BotoCoreError, ValueError) as e:
        raise ConfigurationError(f"The bucket could not be read: {e}") from e


def _explain_refusal(error: Any, bucket_name: str, key: str | None) -> str:
    code = str(error.response.get("Error", {}).get("Code", ""))
    if code in NO_PERMISSION_CODES:
        return _explain_no_permission(bucket_name, key)
    if code in CHANGED_FILE_CODES and key:
        return f"'{key}' changed while it was read. It is fetched again next time."
    if code in EXPLANATIONS:
        return EXPLANATIONS[code].format(bucket=bucket_name, key=key)
    return f"The storage refused: {code or error}"


def _explain_no_permission(bucket_name: str, key: str | None) -> str:
    if key:
        return f"No permission to read '{key}'. The sign-in needs s3:GetObject."
    return (
        f"No permission to read the bucket '{bucket_name}'. The sign-in needs "
        "s3:ListBucket."
    )
