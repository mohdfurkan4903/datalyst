import math
import ssl
import threading
from collections.abc import Iterator
from contextlib import contextmanager

import urllib3
from clickhouse_connect.driver import Client, create_client

from datalyst.connectors.clickhouse.address import Address
from datalyst.connectors.clickhouse.errors import explain_error
from datalyst.connectors.clickhouse.limits import LimitedPoolManager
from datalyst.connectors.tls_context import build_context
from datalyst.connectors.tunnel import Tunnel
from datalyst.core.connection import ConnectionSettings, TlsSettings
from datalyst.core.exceptions import ALL_CONNECTIONS_BUSY

READ_TIMEOUT_MARGIN_SECONDS = 5
# ClickHouse differs from standard SQL in ways that give wrong answers without
# an error. These settings undo that.
STANDARD_SQL = {
    # A LEFT JOIN without a match gives NULL, not 0 or ''.
    "join_use_nulls": 1,
    # Tables that keep old versions of a row show only the newest one.
    "final": 1,
    # A plain UNION removes duplicates instead of being refused.
    "union_default_mode": "DISTINCT",
}


class ClickHouseConnection:
    """Connects when it is first used, through an SSH tunnel if there is one."""

    def __init__(
        self,
        settings: ConnectionSettings,
        address: Address,
        database: str,
        *,
        timeout_seconds: float,
        pool_max_size: int,
        connect_timeout_seconds: float,
        learn_ssh_host_key: bool,
    ) -> None:
        self._address = address
        self._database = database
        self._tls_context = _tls_context(settings.tls, address)
        # Without a password, the client certificate is what signs in.
        self._signs_in_by_certificate = bool(
            settings.tls and settings.tls.client_cert and not address.password
        )
        self.tunnel = _make_tunnel(
            settings, address, connect_timeout_seconds, learn_ssh_host_key
        )
        self._timeout_seconds = timeout_seconds
        self._connect_timeout_seconds = connect_timeout_seconds
        self._pool_size = pool_max_size
        self._free_places = threading.BoundedSemaphore(pool_max_size)
        self._lock = threading.Lock()
        self._client: Client | None = None

    def client(self) -> Client:
        with self._lock:
            if self._client is None:
                self._client = self._connect()
            return self._client

    @contextmanager
    def client_for_query(self) -> Iterator[Client]:
        """Waits while as many queries are running as the pool has connections."""
        if not self._free_places.acquire(timeout=self._connect_timeout_seconds):
            raise TimeoutError(ALL_CONNECTIONS_BUSY)
        try:
            yield self.client()
        finally:
            self._free_places.release()

    def explain(self, error: BaseException) -> str:
        return explain_error(error, self._address, self._database)

    def close(self) -> None:
        with self._lock:
            client, self._client = self._client, None
        if client is not None:
            client.http.clear()
        if self.tunnel is not None:
            self.tunnel.close()

    def _connect(self) -> Client:
        host, port = self._address.host, self._address.port
        if self.tunnel is not None:
            host, port = "127.0.0.1", self.tunnel.start()
        connect_timeout = math.ceil(self._connect_timeout_seconds)
        read_timeout = math.ceil(self._timeout_seconds) + READ_TIMEOUT_MARGIN_SECONDS
        client = create_client(
            interface="https" if self._tls_context else "http",
            host=host,
            port=port,
            username=self._address.user,
            password=self._address.password,
            database=self._database,
            connect_timeout=connect_timeout,
            # While connecting; longer than for others, as a ClickHouse Cloud
            # service that was asleep first has to wake up.
            send_receive_timeout=min(read_timeout, 3 * connect_timeout),
            client_name="Datalyst",
            # A session runs one query at a time.
            autogenerate_session_id=False,
            # Only tells the driver how to sign in: the context holds the files.
            client_cert="uploaded" if self._signs_in_by_certificate else None,
            # Its size could otherwise only be known after unpacking it.
            compress=False,
            pool_mgr=self._pool_manager(),
        )
        client.timeout = urllib3.Timeout(connect=connect_timeout, read=read_timeout)
        self._change_settings(client)
        return client

    def _pool_manager(self) -> LimitedPoolManager:
        tls_options = {}
        if self._tls_context:
            # The TLS context checks the name.
            tls_options = {"ssl_context": self._tls_context, "assert_hostname": False}
        return LimitedPoolManager(
            num_pools=1, maxsize=self._pool_size, retries=False, **tls_options
        )

    def _change_settings(self, client: Client) -> None:
        wanted = {
            "readonly": 1,
            "max_execution_time": math.ceil(self._timeout_seconds),
            # Stop working on a query nobody reads the answer of.
            "cancel_http_readonly_queries_on_client_close": 1,
            **STANDARD_SQL,
        }
        for name, value in wanted.items():
            if may_change_setting(client, name):
                client.set_client_setting(name, value)


def may_change_setting(client: Client, name: str) -> bool:
    """A user who is read-only already may not change any setting."""
    setting = client.server_settings.get(name)
    return setting is not None and not setting.readonly


def _tls_context(tls: TlsSettings | None, address: Address) -> ssl.SSLContext | None:
    if not address.tls_mode:
        return None
    return build_context(tls or TlsSettings(), address.tls_mode, address.host)


def _make_tunnel(
    settings: ConnectionSettings,
    address: Address,
    timeout_seconds: float,
    learn_host_key: bool,
) -> Tunnel | None:
    if not settings.ssh:
        return None
    return Tunnel(
        settings.ssh,
        address.host,
        address.port,
        timeout_seconds=timeout_seconds,
        learn_host_key=learn_host_key,
    )
