from typing import Any
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, model_validator

from datalyst.core.connection.cloud_auth import CloudAuth
from datalyst.core.connection.google_sheets import GoogleSheets
from datalyst.core.connection.s3_bucket import S3Bucket
from datalyst.core.connection.ssh_tunnel import SshTunnel
from datalyst.core.connection.tls import TlsMode, TlsSettings

# Sources that are files on this server, so nothing is connected to.
FILE_SCHEMES = frozenset({"files", "sqlite", "sqlite-upload", "google-sheets", "s3"})


class ConnectionSettings(BaseModel):
    """Everything needed to connect, secrets included. Never sent to browsers:
    see ``describe`` for the safe summary."""

    url: str = Field(min_length=1)
    tls: TlsSettings | None = None
    ssh: SshTunnel | None = None
    cloud_auth: CloudAuth | None = None
    google_sheets: GoogleSheets | None = None
    s3: S3Bucket | None = None

    @model_validator(mode="after")
    def _check_that_parts_fit(self) -> "ConnectionSettings":
        scheme = urlsplit(self.url).scheme.lower()
        if scheme in FILE_SCHEMES and (self.tls or self.ssh or self.cloud_auth):
            raise ValueError("A file has no encryption, tunnel or sign-in settings.")
        if self.google_sheets and scheme != "google-sheets":
            raise ValueError("Google Sheets are not part of a database connection.")
        if self.s3 and scheme != "s3":
            raise ValueError("A bucket is not part of a database connection.")
        if self.cloud_auth and self.tls and self.tls.mode == TlsMode.DISABLE:
            raise ValueError(
                "Cloud sign-in needs TLS: choose a mode other than disable."
            )
        return self

    @property
    def scheme(self) -> str:
        return urlsplit(self.url).scheme.lower().split("+")[0]

    def options(self) -> dict[str, Any] | None:
        """The parts beyond the address, as stored next to it."""
        parts = self.model_dump(exclude={"url"}, exclude_none=True, mode="json")
        return parts or None

    @classmethod
    def from_parts(
        cls, url: str, options: dict[str, Any] | None
    ) -> "ConnectionSettings":
        return cls(url=url, **(options or {}))
