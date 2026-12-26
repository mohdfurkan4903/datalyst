import functools
import threading
from typing import Any
from urllib.parse import urlsplit

from pymongo import MongoClient
from pymongo.errors import ConfigurationError as DriverConfigurationError

from datalyst.connectors.mongodb.connection_options import (
    tls_options,
    with_host,
    without_option,
)
from datalyst.connectors.mongodb.errors import DEFAULT_PORT, Hosts, explain_error
from datalyst.connectors.pem_files import PemFiles
from datalyst.connectors.tunnel import Tunnel
from datalyst.core.connection import ConnectionSettings, host_list
from datalyst.core.exceptions import ConfigurationError, QueryExecutionError


class MongoConnection:
    """Connects when it is first used, through an SSH tunnel if there is one."""

    def __init__(
        self,
        settings: ConnectionSettings,
        *,
        timeout_ms: int,
        pool_max_size: int,
        connect_timeout_seconds: float,
        learn_ssh_host_key: bool,
    ) -> None:
        self._settings = settings
        self._hosts: Hosts = host_list(settings.url)
        self._tls_options = tls_options(settings)
        self._pem = PemFiles()
        self.tunnel = _make_tunnel(
            settings, self._hosts, connect_timeout_seconds, learn_ssh_host_key
        )
        self._timeout_ms = timeout_ms
        self._pool_size = pool_max_size
        self._connect_ms = int(connect_timeout_seconds * 1000)
        self._lock = threading.Lock()
        self._client: MongoClient | None = None

    def client(self) -> MongoClient:
        with self._lock:
            if self._client is None:
                self._client = self._connect()
            return self._client

    def explain(self, error: BaseException) -> str:
        return explain_error(error, self._hosts)

    def close(self) -> None:
        with self._lock:
            client, self._client = self._client, None
        if client is not None:
            client.close()
        if self.tunnel is not None:
            self.tunnel.close()
        self._pem.close()

    def _connect(self) -> MongoClient:
        url, options = self._settings.url, self._tls_options | self._certificate_files()
        if self.tunnel is not None:
            url = with_host(url, f"127.0.0.1:{self.tunnel.start()}")
            # Otherwise the driver goes on to the addresses the servers know each
            # other by, around the tunnel.
            url = without_option(url, "replicaset")
            options["directConnection"] = True
        try:
            client: MongoClient = MongoClient(
                url,
                appname="Datalyst",
                maxPoolSize=self._pool_size,
                connect=False,
                serverSelectionTimeoutMS=self._connect_ms,
                connectTimeoutMS=self._connect_ms,
                # The server stops first; this is for one that stopped answering.
                socketTimeoutMS=self._timeout_ms + 5000,
                waitQueueTimeoutMS=self._connect_ms,
                uuidRepresentation="standard",
                # A text that isn't valid UTF-8 shouldn't make a row unreadable.
                unicode_decode_error_handler="replace",
                # Nor should a date after the year 9999, which Python doesn't have.
                datetime_conversion="DATETIME_AUTO",
                **options,
            )
        except (DriverConfigurationError, ValueError, OSError) as e:
            raise QueryExecutionError(self.explain(e)) from e
        if self.tunnel is not None:
            _check_certificate_for(client, self._hosts[0][0])
        return client

    def _certificate_files(self) -> dict[str, Any]:
        tls, options = self._settings.tls, {}
        if tls and tls.ca_cert:
            options["tlsCAFile"] = self._pem.write("ca.pem", tls.ca_cert)
        if tls and tls.client_cert and tls.client_key:
            options["tlsCertificateKeyFile"] = self._pem.write(
                "client.pem", tls.client_key + tls.client_cert
            )
        return options


def _make_tunnel(
    settings: ConnectionSettings, hosts: Hosts, timeout_seconds: float, learn: bool
) -> Tunnel | None:
    if not settings.ssh:
        return None
    srv = urlsplit(settings.url).scheme.lower().endswith("+srv")
    if srv or len(hosts) != 1:
        raise ConfigurationError(
            "An SSH tunnel leads to one server: give a mongodb:// address with a "
            "single host and port, not mongodb+srv:// or a list of hosts."
        )
    host, port = hosts[0]
    return Tunnel(
        settings.ssh,
        host,
        port or DEFAULT_PORT,
        timeout_seconds=timeout_seconds,
        learn_host_key=learn,
    )


def _check_certificate_for(client: MongoClient, host: str) -> None:
    """Check the certificate against the server's real name, not the tunnel's
    local address. The driver has no option for it."""
    context = client.options.pool_options._ssl_context
    if context is None:
        return
    wrap = context.wrap_socket

    @functools.wraps(wrap)
    def named(sock: Any, *args: Any, **options: Any) -> Any:
        return wrap(sock, *args, **{**options, "server_hostname": host})

    try:
        context.wrap_socket = named
    except AttributeError as e:
        raise ConfigurationError(
            "TLS through an SSH tunnel doesn't work with the pyopenssl package "
            "installed: remove it."
        ) from e
