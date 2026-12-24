from enum import StrEnum
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator, model_validator


class S3SignIn(StrEnum):
    KEYS = "keys"
    SERVER = "server"  # the IAM role or environment of this server
    NONE = "none"  # a public bucket


class S3Bucket(BaseModel):
    """The bucket, or a folder in it, that a source is fetched from."""

    bucket: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{1,62}$")
    folder: str = Field(default="", max_length=1000)
    region: str | None = Field(default=None, pattern=r"^[a-z0-9-]{1,40}$")
    # Of a storage other than Amazon's, such as Cloudflare R2 or MinIO.
    endpoint: str | None = Field(default=None, max_length=300)
    sign_in: S3SignIn = S3SignIn.KEYS
    access_key: str | None = Field(default=None, max_length=300)
    secret_key: str | None = Field(default=None, max_length=300)

    @field_validator("folder")
    @classmethod
    def _end_with_a_slash(cls, value: str) -> str:
        """So that "sales" does not also find "sales-old/"."""
        folder = value.strip().strip("/")
        return f"{folder}/" if folder else ""

    @field_validator("endpoint")
    @classmethod
    def _read_endpoint(cls, value: str | None) -> str | None:
        if not value:
            return None
        if not _is_plain_web_address(value):
            raise ValueError(
                "The endpoint is an address such as https://storage.example.com, "
                "without the bucket."
            )
        return value.rstrip("/")

    @model_validator(mode="after")
    def _check_the_sign_in(self) -> "S3Bucket":
        if self.sign_in != S3SignIn.KEYS:
            self.access_key = self.secret_key = None
        elif not (self.access_key and self.secret_key):
            raise ValueError("Enter the access key and the secret key.")
        if self.sign_in == S3SignIn.SERVER and self.endpoint:
            raise ValueError(
                "This server's own sign-in is for Amazon S3. Use an access key for "
                "other storage."
            )
        return self


def _is_plain_web_address(text: str) -> bool:
    """Only a scheme and a host, perhaps with a port."""
    parts = urlsplit(text)
    has_more = parts.username or parts.path.strip("/") or parts.query
    return parts.scheme in ("http", "https") and bool(parts.hostname) and not has_more
