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

import base64
import hashlib
from enum import StrEnum
from typing import Any
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit

from pydantic import BaseModel, Field, field_validator, model_validator

PEM_MAX_LENGTH = 64_000


class TlsMode(StrEnum):
    DISABLE = "disable"  # never encrypt
    PREFER = "prefer"  # encrypt if the server can
    REQUIRE = "require"  # always encrypt, don't check the server
    VERIFY_CA = "verify-ca"  # encrypt, and the server's certificate must be trusted
    VERIFY_FULL = "verify-full"  # ... and issued for the host name connected to


VERIFYING = frozenset({TlsMode.VERIFY_CA, TlsMode.VERIFY_FULL})
ENCRYPTING = VERIFYING | {TlsMode.REQUIRE}


# Sources that are files on this server, so nothing is connected to.
FILE_SCHEMES = frozenset({"files", "sqlite", "sqlite-upload", "google-sheets", "s3"})


class CloudProvider(StrEnum):
    AWS = "aws"
    AZURE = "azure"
    GCP = "gcp"


def _pem(value: str | None, kind: str) -> str | None:
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    if len(text) > PEM_MAX_LENGTH:
        raise ValueError(f"The {kind} is too large to be a PEM file.")
    if "-----BEGIN " not in text or "-----END " not in text:
        raise ValueError(
            f"The {kind} must be in PEM format (text starting with '-----BEGIN')."
        )
    return text + "\n"


class TlsSettings(BaseModel):
    mode: TlsMode | None = None  # None: the driver's default
    ca_cert: str | None = None
    client_cert: str | None = None
    client_key: str | None = None

    @field_validator("ca_cert")
    @classmethod
    def _ca(cls, value: str | None) -> str | None:
        return _pem(value, "CA certificate")

    @field_validator("client_cert")
    @classmethod
    def _cert(cls, value: str | None) -> str | None:
        return _pem(value, "client certificate")

    @field_validator("client_key")
    @classmethod
    def _key(cls, value: str | None) -> str | None:
        return _pem(value, "client key")

    @model_validator(mode="after")
    def _pairs(self) -> "TlsSettings":
        if bool(self.client_cert) != bool(self.client_key):
            raise ValueError(
                "A client certificate needs its key, and a key needs its certificate."
            )
        if self.mode == TlsMode.DISABLE and (self.ca_cert or self.client_cert):
            raise ValueError("Certificates need TLS: choose a mode other than disable.")
        return self


class SshTunnel(BaseModel):
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(default=22, ge=1, le=65535)
    user: str = Field(min_length=1, max_length=255)
    password: str | None = None
    private_key: str | None = None
    passphrase: str | None = None
    # The server's public key as "type base64" (as in known_hosts). Learned on
    # the first successful test when left empty, then required to match.
    host_key: str | None = None

    @field_validator("private_key")
    @classmethod
    def _private_key(cls, value: str | None) -> str | None:
        return _pem(value, "SSH private key")

    @field_validator("host_key")
    @classmethod
    def _host_key(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        parts = value.split()
        # Accept a known_hosts line ("host type key") as well as "type key".
        if len(parts) >= 3 and not parts[0].startswith(("ssh-", "ecdsa-")):
            parts = parts[1:]
        if len(parts) < 2 or not parts[0].startswith(("ssh-", "ecdsa-")):
            raise ValueError(
                "The SSH host key must look like 'ssh-ed25519 AAAA...' (a line "
                "from known_hosts or the server's .pub file)."
            )
        return f"{parts[0]} {parts[1]}"

    @model_validator(mode="after")
    def _some_way_in(self) -> "SshTunnel":
        if not self.password and not self.private_key:
            raise ValueError("The SSH tunnel needs a password or a private key.")
        return self


class CloudAuth(BaseModel):
    provider: CloudProvider
    # AWS only; worked out from an RDS host name when left empty.
    region: str | None = Field(default=None, max_length=40)


class GoogleSheet(BaseModel):
    id: str = Field(min_length=20, max_length=200, pattern=r"^[A-Za-z0-9_-]+$")
    # From File, Share, Publish to web: its id opens nothing else.
    published: bool = False


class GoogleSheets(BaseModel):
    """The spreadsheets a source is fetched from."""

    sheets: list[GoogleSheet] = Field(min_length=1)
    # The JSON key of a service account. Without it, the sheets are shared by link.
    key: str | None = None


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
    def _as_prefix(cls, value: str) -> str:
        """Ends with a slash: "sales" should not also find "sales-old/"."""
        value = value.strip().strip("/")
        return f"{value}/" if value else ""

    @field_validator("endpoint")
    @classmethod
    def _address(cls, value: str | None) -> str | None:
        if not value:
            return None
        parts = urlsplit(value)
        if (
            parts.scheme not in ("http", "https")
            or not parts.hostname
            or parts.username
            or parts.path.strip("/")
            or parts.query
        ):
            raise ValueError(
                "The endpoint is an address such as https://storage.example.com, "
                "without the bucket."
            )
        return value.rstrip("/")

    @model_validator(mode="after")
    def _complete(self) -> "S3Bucket":
        if self.sign_in == S3SignIn.KEYS:
            if not (self.access_key and self.secret_key):
                raise ValueError("Enter the access key and the secret key.")
        else:
            self.access_key = self.secret_key = None
        if self.sign_in == S3SignIn.SERVER and self.endpoint:
            raise ValueError(
                "This server's own sign-in is for Amazon S3. Use an access key for "
                "other storage."
            )
        return self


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
    def _consistent(self) -> "ConnectionSettings":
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
        data = self.model_dump(exclude={"url"}, exclude_none=True, mode="json")
        return data or None

    @classmethod
    def from_parts(
        cls, url: str, options: dict[str, Any] | None
    ) -> "ConnectionSettings":
        return cls(url=url, **(options or {}))


# Address options that hold a secret (libpq allows ?password=...). Shown masked,
# and a masked value sent back keeps the stored one.
SECRET_QUERY_KEYS = frozenset(
    {
        "password",
        "sslpassword",
        "ssl-key-password",
        # MongoDB
        "tlscertificatekeyfilepassword",
        "authmechanismproperties",  # may hold an AWS session token
        "proxypassword",
    }
)
MASK = "********"

SECRET_FIELDS = {
    "tls": ("ca_cert", "client_cert", "client_key"),
    "ssh": ("password", "private_key", "passphrase"),
    "google_sheets": ("key",),
    "s3": ("secret_key",),
}


def describe(connection: ConnectionSettings) -> dict[str, Any]:
    """A summary safe to show admins: no password, key or certificate, only
    whether each is set."""
    parts = urlsplit(connection.url)
    if "," in parts.netloc:
        host, port = parts.netloc.rpartition("@")[2], None
    else:
        host, port = parts.hostname, parts.port
    summary: dict[str, Any] = {
        "kind": connection.scheme,
        "host": host,
        "port": port,
        "srv": parts.scheme.lower().endswith("+srv"),
        "database": unquote(parts.path).lstrip("/") or None,
        "user": parts.username,
        "has_password": bool(parts.password)
        or any(k.lower() in SECRET_QUERY_KEYS for k, _ in parse_qsl(parts.query)),
        "query": _masked_query(parts.query) or None,
        "tls": None,
        "ssh": None,
        "google_sheets": None,
        "s3": None,
        "cloud_auth": connection.cloud_auth.model_dump(mode="json")
        if connection.cloud_auth
        else None,
    }
    for section, secrets in SECRET_FIELDS.items():
        value = getattr(connection, section)
        if value is None:
            continue
        shown = value.model_dump(mode="json", exclude=set(secrets))
        for name in secrets:
            shown[f"has_{name}"] = bool(getattr(value, name))
        summary[section] = shown
    if connection.ssh and connection.ssh.host_key:
        summary["ssh"]["host_key_fingerprint"] = host_key_fingerprint(
            connection.ssh.host_key
        )
    return summary


def host_list(url: str) -> list[tuple[str, int | None]]:
    """The hosts in an address: MongoDB takes several, separated by commas."""
    hosts = []
    for one in urlsplit(url).netloc.rpartition("@")[2].split(","):
        parts = urlsplit(f"//{one}")
        hosts.append((parts.hostname or "localhost", parts.port))
    return hosts


def _masked_query(query: str) -> str:
    pairs = parse_qsl(query, keep_blank_values=True)
    return urlencode(
        [(k, MASK if k.lower() in SECRET_QUERY_KEYS else v) for k, v in pairs],
        safe="*",
    )


def _unmask_query(url: str, old_url: str) -> str:
    """Put stored secret options back where the edit sent them masked."""
    parts = urlsplit(url)
    if MASK not in parts.query:
        return url
    stored = {
        k.lower(): v
        for k, v in parse_qsl(urlsplit(old_url).query, keep_blank_values=True)
    }
    pairs = [
        (k, stored.get(k.lower(), "") if v == MASK else v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
    ]
    return urlunsplit(parts._replace(query=urlencode(pairs)))


def host_key_fingerprint(host_key: str) -> str:
    """SHA256:... as ``ssh-keygen -lf`` prints it, for checking a key by eye."""
    raw = base64.b64decode(host_key.split()[1])
    digest = base64.b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")
    return f"SHA256:{digest}"


def merge_secrets(
    new: dict[str, Any] | ConnectionSettings, old: ConnectionSettings | None
) -> ConnectionSettings:
    """Apply an edit. The edit form never sees stored secrets, so it sends only
    what changed: a secret left out (None) keeps the stored one, and an empty
    string removes it. This covers the address's password too, which can be
    sent apart from the address as ``password``; an address without one keeps
    the stored password. Validation happens after merging, so an edit may leave
    out a key the tunnel needs."""
    data = new.model_dump() if isinstance(new, ConnectionSettings) else dict(new)
    data = {key: (dict(v) if isinstance(v, dict) else v) for key, v in data.items()}
    password = data.pop("password", None)
    if old is not None and not data.get("url"):
        data["url"] = old.url  # address unchanged
    if old is not None:
        for section, secrets in SECRET_FIELDS.items():
            current, before = data.get(section), getattr(old, section)
            if not current:
                continue
            for name in secrets:
                if current.get(name) is None and before is not None:
                    current[name] = getattr(before, name)
                elif current.get(name) == "":
                    current[name] = None
        ssh = data.get("ssh")
        if ssh and old.ssh and not ssh.get("host_key"):
            same_server = (ssh.get("host"), int(ssh.get("port") or 22)) == (
                old.ssh.host,
                old.ssh.port,
            )
            if same_server and ssh.get("host_key") is None:
                ssh["host_key"] = old.ssh.host_key
    url = str(data.get("url") or "")
    if old is not None and url:
        url = data["url"] = _unmask_query(url, old.url)
    if password is not None:
        data["url"] = with_password(url, password or None)
    elif old is not None and url and urlsplit(url).password is None:
        kept = urlsplit(old.url).password
        if kept is not None and urlsplit(url).username:
            data["url"] = with_password(url, unquote(kept))
    for section in SECRET_FIELDS:
        if isinstance(data.get(section), dict):
            data[section] = {
                k: (None if v == "" else v) for k, v in data[section].items()
            }
    return ConnectionSettings.model_validate(data)


def with_password(url: str, password: str | None) -> str:
    """The address with its password replaced (or removed when None)."""
    parts = urlsplit(url)
    if not parts.username:
        if password:
            raise ValueError("A password needs a user name in the address.")
        return url
    host = parts.netloc.rpartition("@")[2]
    user = quote(unquote(parts.username), safe="")
    auth = f"{user}:{quote(password, safe='')}" if password else user
    return urlunsplit(parts._replace(netloc=f"{auth}@{host}"))


def explain_tls_problem(text: str) -> str | None:
    """A plain explanation of a driver's TLS error, or None if it isn't one."""
    lowered = text.lower()
    if "certificate verify failed" in lowered:
        detail = text[lowered.index("certificate verify failed") :]
        detail = detail.split(":", 1)[-1].strip(" )'\"") or "not trusted"
        if "mismatch" in detail or "hostname" in detail.replace(" ", ""):
            return (
                f"The server's TLS certificate is not for this host name ({detail}). "
                "Connect using the host name the certificate was issued for, or "
                "use the verify-ca mode, which checks the certificate but not the name."
            )
        return (
            f"The server's TLS certificate is not trusted ({detail}). Upload the CA "
            "certificate that signed it (your cloud provider publishes one, for "
            "example the Amazon RDS CA bundle)."
        )
    if "does not match host name" in lowered or "doesn't match" in lowered:
        return (
            f"The server's TLS certificate is not for this host name: {text}. "
            "Connect using the host name in the certificate, or use verify-ca."
        )
    if (
        "server does not support ssl" in lowered
        or "ssl is required but the server doesn't support it" in lowered
    ):
        return (
            "The server does not offer TLS, but this connection requires it. Turn "
            "TLS on at the server, or choose the prefer or disable mode."
        )
    if "root certificate file" in lowered and "does not exist" in lowered:
        return (
            "No CA certificate to check the server with: upload one, or choose the "
            "require mode."
        )
    return None
