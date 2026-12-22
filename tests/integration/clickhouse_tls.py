"""A ClickHouse server with an HTTPS port, with a certificate from a test CA
that names only ``localhost``, and a user who signs in with a certificate."""

import os
import shutil
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import pytest

from datalyst.connectors.clickhouse import ClickHouseDataSource
from datalyst.connectors.connection import ConnectionSettings, TlsSettings
from tests.certs import TestCA, make_ca
from tests.integration.tls_servers import docker_available

IMAGE = os.getenv(
    "DATALYST_TEST_TLS_CLICKHOUSE_IMAGE", "clickhouse/clickhouse-server:25.8"
)
PASSWORD = "Tls-test-1"
CONFIG = """\
<clickhouse>
  <https_port>8443</https_port>
  <openSSL><server>
    <certificateFile>/certs/server.pem</certificateFile>
    <privateKeyFile>/certs/server.key</privateKeyFile>
    <caConfig>/certs/ca.pem</caConfig>
    <verificationMode>relaxed</verificationMode>
    <loadDefaultCAFile>false</loadDefaultCAFile>
  </server></openSSL>
</clickhouse>
"""


@dataclass
class ClickHouseTls:
    ca: TestCA
    port: int
    plain_port: int

    def url(self, host: str = "localhost", query: str = "", auth: str = "") -> str:
        auth = auth or f"admin:{PASSWORD}"
        suffix = f"?{query}" if query else ""
        return f"clickhouse://{auth}@{host}:{self.port}/{suffix}"


def _docker(*args: str) -> str:
    result = subprocess.run(
        ["docker", *args], capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise RuntimeError(f"docker {args[0]} failed: {result.stderr.strip()}")
    return result.stdout.strip()


@pytest.fixture(scope="session")
def clickhouse_tls():
    if not docker_available():
        message = "Docker is needed to start the ClickHouse with TLS."
        if os.getenv("DATALYST_TEST_REQUIRE_DATABASES"):
            pytest.fail(message)
        pytest.skip(message)
    ca = make_ca()
    folder = Path(tempfile.mkdtemp(prefix="datalyst-clickhouse-tls-"))
    folder.chmod(0o755)
    for name, text in {
        "server.pem": ca.server.cert,
        "server.key": ca.server.key,
        "ca.pem": ca.ca.cert,
        "tls.xml": CONFIG,
        "users.sql": f"CREATE USER {ca.client_user} IDENTIFIED WITH "
        f"ssl_certificate CN '{ca.client_user}';",
    }.items():
        (folder / name).write_text(text)
        (folder / name).chmod(0o644)
    name = f"dl-tls-clickhouse-{uuid.uuid4().hex[:8]}"
    try:
        _docker(
            *("run", "-d", "--rm", "--name", name),
            *("-p", "127.0.0.1::8443", "-p", "127.0.0.1::8123"),
            *("-e", "CLICKHOUSE_USER=admin", "-e", f"CLICKHOUSE_PASSWORD={PASSWORD}"),
            *("-e", "CLICKHOUSE_DEFAULT_ACCESS_MANAGEMENT=1"),
            *("-v", f"{folder}:/certs:ro"),
            *("-v", f"{folder}/tls.xml:/etc/clickhouse-server/config.d/tls.xml:ro"),
            *("-v", f"{folder}/users.sql:/docker-entrypoint-initdb.d/users.sql:ro"),
            IMAGE,
        )

        def port(inside: int) -> int:
            shown = _docker("port", name, f"{inside}/tcp").splitlines()[0]
            return int(shown.rsplit(":", 1)[1])

        server = ClickHouseTls(ca, port(8443), port(8123))
        deadline = time.monotonic() + 60
        while True:
            try:
                with ClickHouseDataSource(
                    ConnectionSettings(
                        url=server.url(), tls=TlsSettings(mode="require")
                    )
                ) as source:
                    # The server restarts once after running the setup file.
                    users = source.execute("SELECT name FROM system.users").rows
                if [ca.client_user] in users:
                    break
            except Exception as e:
                if time.monotonic() > deadline:
                    logs = _docker("logs", "--tail", "20", name)
                    raise RuntimeError(f"ClickHouse did not start: {e}\n{logs}") from e
            time.sleep(0.5)
        yield server
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)
        shutil.rmtree(folder, ignore_errors=True)
