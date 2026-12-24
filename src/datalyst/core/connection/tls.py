from enum import StrEnum

from pydantic import BaseModel, field_validator, model_validator

from datalyst.core.connection.pem import read_pem


class TlsMode(StrEnum):
    DISABLE = "disable"  # never encrypt
    PREFER = "prefer"  # encrypt if the server can
    REQUIRE = "require"  # always encrypt, don't check the server
    VERIFY_CA = "verify-ca"  # encrypt, and the server's certificate must be trusted
    VERIFY_FULL = "verify-full"  # ... and issued for the host name connected to


VERIFYING = frozenset({TlsMode.VERIFY_CA, TlsMode.VERIFY_FULL})
ENCRYPTING = VERIFYING | {TlsMode.REQUIRE}


class TlsSettings(BaseModel):
    mode: TlsMode | None = None  # None: the driver's default
    ca_cert: str | None = None
    client_cert: str | None = None
    client_key: str | None = None

    @field_validator("ca_cert")
    @classmethod
    def _read_ca_cert(cls, value: str | None) -> str | None:
        return read_pem(value, "CA certificate")

    @field_validator("client_cert")
    @classmethod
    def _read_client_cert(cls, value: str | None) -> str | None:
        return read_pem(value, "client certificate")

    @field_validator("client_key")
    @classmethod
    def _read_client_key(cls, value: str | None) -> str | None:
        return read_pem(value, "client key")

    @model_validator(mode="after")
    def _check_that_parts_fit(self) -> "TlsSettings":
        if bool(self.client_cert) != bool(self.client_key):
            raise ValueError(
                "A client certificate needs its key, and a key needs its certificate."
            )
        if self.mode == TlsMode.DISABLE and (self.ca_cert or self.client_cert):
            raise ValueError("Certificates need TLS: choose a mode other than disable.")
        return self
