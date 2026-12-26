"""What people see of a stored connection, and how their edits are merged into it.
Stored secrets never leave the server, so an edit can't contain them."""

from typing import Any
from urllib.parse import unquote, urlsplit

from pydantic import BaseModel

from datalyst.core.connection.address import (
    MASK,
    check_address,
    has_password,
    masked_options,
    servers,
    unmask_options,
    with_password,
)
from datalyst.core.connection.cloud_auth import CloudAuth
from datalyst.core.connection.google_sheets import GoogleSheets
from datalyst.core.connection.s3_bucket import S3Bucket
from datalyst.core.connection.settings import ConnectionSettings
from datalyst.core.connection.ssh_tunnel import SshTunnel, host_key_fingerprint
from datalyst.core.connection.tls import TlsSettings

SECTIONS: dict[str, type[BaseModel]] = {
    "tls": TlsSettings,
    "ssh": SshTunnel,
    "cloud_auth": CloudAuth,
    "google_sheets": GoogleSheets,
    "s3": S3Bucket,
}
SECRET_FIELDS = {
    "tls": ("ca_cert", "client_cert", "client_key"),
    "ssh": ("password", "private_key", "passphrase"),
    "google_sheets": ("key",),
    "s3": ("secret_key",),
}


def describe(connection: ConnectionSettings) -> dict[str, Any]:
    """A summary safe to show admins: no password, key or certificate, only
    whether each is set."""
    cloud_auth = connection.cloud_auth
    summary = {
        "kind": connection.scheme,
        **_describe_address(connection.url),
        "cloud_auth": cloud_auth.model_dump(mode="json") if cloud_auth else None,
    }
    for section, secrets in SECRET_FIELDS.items():
        summary[section] = _describe_section(getattr(connection, section), secrets)
    if connection.ssh and connection.ssh.host_key:
        fingerprint = host_key_fingerprint(connection.ssh.host_key)
        summary["ssh"]["host_key_fingerprint"] = fingerprint
    return summary


def _describe_address(url: str) -> dict[str, Any]:
    parts = urlsplit(url)
    has_several_hosts = "," in parts.netloc
    return {
        "host": parts.netloc.rpartition("@")[2]
        if has_several_hosts
        else parts.hostname,
        "port": None if has_several_hosts else parts.port,
        "srv": parts.scheme.lower().endswith("+srv"),
        "database": unquote(parts.path).lstrip("/") or None,
        "user": parts.username,
        "has_password": has_password(url),
        "query": masked_options(url) or None,
    }


def _describe_section(
    section: BaseModel | None, secrets: tuple[str, ...]
) -> dict[str, Any] | None:
    if section is None:
        return None
    shown = section.model_dump(mode="json", exclude=set(secrets))
    are_set = {f"has_{name}": bool(getattr(section, name)) for name in secrets}
    return {**shown, **are_set}


def merge_secrets(
    new: dict[str, Any] | ConnectionSettings, old: ConnectionSettings | None
) -> ConnectionSettings:
    """Applies an edit, in which a secret left out (None) keeps the stored one and
    an empty text removes it. That goes for the address's password too, which can
    also be sent apart from the address, as ``password``.

    The result is checked only after merging, so an edit may leave out a key that
    the tunnel needs."""
    sent = new.model_dump() if isinstance(new, ConnectionSettings) else new
    data = {
        name: dict(part) if isinstance(part, dict) else part
        for name, part in sent.items()
    }
    password = data.pop("password", None)
    _refuse_unknown_fields(data)
    if data.get("url"):
        check_address(data["url"])
    if old is not None:
        data["url"] = data.get("url") or old.url
        if password is None and _goes_elsewhere(data, old):
            _refuse_stored_password(data["url"], old.url)
        data["url"] = unmask_options(data["url"], old.url)
        _keep_stored_secrets(data, old)
    if password is not None:
        data["url"] = with_password(data.get("url") or "", password or None)
    elif old is not None:
        data["url"] = _with_stored_password(data["url"], old.url)
    for section in SECRET_FIELDS:
        if isinstance(data.get(section), dict):
            data[section] = _without_empty_texts(data[section])
    return ConnectionSettings.model_validate(data)


def _refuse_unknown_fields(data: dict[str, Any]) -> None:
    """A misspelt "tls" or "mode" must not connect without encryption."""
    parts = ConnectionSettings.model_fields
    unknown = [name for name in data if name not in parts]
    for part, model in SECTIONS.items():
        sent = data.get(part)
        if isinstance(sent, dict):
            fields = model.model_fields
            unknown += [f"{part}.{name}" for name in sent if name not in fields]
    if unknown:
        raise ValueError(f"There is no field {', '.join(sorted(unknown))}.")


def _goes_elsewhere(data: dict[str, Any], old: ConnectionSettings) -> bool:
    """Whether the edit connects to, or through, a server the stored one doesn't."""
    ssh = data.get("ssh")
    tunnel = _ssh_server(ssh) if ssh else None
    stored_tunnel = (old.ssh.host, old.ssh.port) if old.ssh else None
    is_known = servers(data["url"]) <= servers(old.url)
    return not is_known or (tunnel is not None and tunnel != stored_tunnel)


def _refuse_stored_password(url: str, stored_url: str) -> None:
    """Whoever runs the other server must not get to see it."""
    parts, stored = urlsplit(url), urlsplit(stored_url)
    is_left_out = bool(parts.username and stored.password and parts.password is None)
    if is_left_out or MASK in parts.query:
        raise ValueError(
            "Enter the password again: this connects to another server than before."
        )


def _ssh_server(ssh: dict[str, Any]) -> tuple[str | None, int]:
    return ssh.get("host"), int(ssh.get("port") or 22)


def _keep_stored_secrets(data: dict[str, Any], old: ConnectionSettings) -> None:
    for section, secrets in SECRET_FIELDS.items():
        sent, stored = data.get(section), getattr(old, section)
        if not sent or stored is None:
            continue
        for name in secrets:
            if (section, name) == ("ssh", "password") and _ssh_server(sent) != (
                stored.host,
                stored.port,
            ):
                continue  # as for the database: not for another server
            if sent.get(name) is None:
                sent[name] = getattr(stored, name)
    if data.get("ssh") and old.ssh:
        _keep_host_key(data["ssh"], old.ssh)


def _keep_host_key(ssh: dict[str, Any], stored: SshTunnel) -> None:
    """Not for another server: that one has a key of its own."""
    if ssh.get("host_key") is not None:
        return
    if _ssh_server(ssh) == (stored.host, stored.port):
        ssh["host_key"] = stored.host_key


def _with_stored_password(url: str, stored_url: str) -> str:
    parts = urlsplit(url)
    stored_password = urlsplit(stored_url).password
    if parts.password is not None or not parts.username or stored_password is None:
        return url
    return with_password(url, unquote(stored_password))


def _without_empty_texts(section: dict[str, Any]) -> dict[str, Any]:
    return {name: None if value == "" else value for name, value in section.items()}
