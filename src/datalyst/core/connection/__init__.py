"""How Datalyst reaches a database: its address plus the optional ways in.

The address (``postgresql://user:password@host:5432/db``) stays the core of a
connection. On top of it a connection can:

- encrypt and check the server (TLS), with an uploaded CA certificate and an
  optional client certificate instead of, or as well as, a password;
- go through an SSH tunnel (a bastion host), checked against its host key;
- sign in with a short-lived cloud token instead of a stored password
  (AWS RDS IAM, Microsoft Entra ID for Azure, Google Cloud SQL IAM).

Certificates and keys are kept as PEM text, so they live in the metastore with
the rest of the connection (encrypted when ``DATALYST_SECRET_KEY`` is set) and
every API and worker process sees the same ones.
"""

from datalyst.core.connection.address import check_address, host_list, with_password
from datalyst.core.connection.cloud_auth import CloudAuth, CloudProvider
from datalyst.core.connection.google_sheets import GoogleSheet, GoogleSheets
from datalyst.core.connection.pem import PEM_MAX_LENGTH
from datalyst.core.connection.s3_bucket import S3Bucket, S3SignIn
from datalyst.core.connection.secrets import describe, merge_secrets
from datalyst.core.connection.settings import FILE_SCHEMES, ConnectionSettings
from datalyst.core.connection.ssh_tunnel import SshTunnel, host_key_fingerprint
from datalyst.core.connection.tls import (
    ENCRYPTING,
    VERIFYING,
    TlsMode,
    TlsSettings,
)

__all__ = [
    "ENCRYPTING",
    "FILE_SCHEMES",
    "PEM_MAX_LENGTH",
    "VERIFYING",
    "CloudAuth",
    "CloudProvider",
    "ConnectionSettings",
    "GoogleSheet",
    "GoogleSheets",
    "S3Bucket",
    "S3SignIn",
    "SshTunnel",
    "TlsMode",
    "TlsSettings",
    "check_address",
    "describe",
    "host_key_fingerprint",
    "host_list",
    "merge_secrets",
    "with_password",
]
