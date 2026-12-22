"""A SQL Server that forces encryption, with a certificate from a test CA.

Started in Docker for the session (it takes a while: SQL Server is big). The
certificate names only ``localhost``, so connecting to 127.0.0.1 with host
name checking must fail while checking the CA alone passes. With
``forceencryption`` on, a client that offers no TLS is refused.
"""

import os
import shutil
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import pytest

from datalyst.connectors.connection import ConnectionSettings, TlsSettings
from datalyst.connectors.sqlserver import SqlServerDataSource
from tests.certs import TestCA, make_ca
from tests.integration.tls_servers import docker_available

IMAGE = os.getenv(
    "DATALYST_TEST_TLS_SQLSERVER_IMAGE", "mcr.microsoft.com/mssql/server:2022-latest"
)
PASSWORD = "Tls-test-Passw0rd!"
MSSQL_CONF = """\
[network]
tlscert = /certs/server.pem
tlskey = /certs/server.key
tlsprotocols = 1.2
forceencryption = 1
"""


@dataclass
class SqlServerTls:
    ca: TestCA
    port: int

    def url(self, host: str = "localhost", query: str = "") -> str:
        suffix = f"?{query}" if query else ""
        return f"sqlserver://sa:{PASSWORD.replace('!', '%21')}@{host}:{self.port}/master{suffix}"


def _docker(*args: str) -> str:
    result = subprocess.run(
        ["docker", *args], capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise RuntimeError(f"docker {args[0]} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def _up(url: str) -> None:
    source = SqlServerDataSource(
        ConnectionSettings(url=url, tls=TlsSettings(mode="require")),
        connect_timeout_seconds=3,
    )
    try:
        source.check()
    finally:
        source.close()


@pytest.fixture(scope="session")
def sqlserver_tls():
    if not docker_available():
        message = "Docker is needed to start the SQL Server with TLS."
        if os.getenv("DATALYST_TEST_REQUIRE_DATABASES"):
            pytest.fail(message)
        pytest.skip(message)
    ca = make_ca(key_type="rsa")
    folder = Path(tempfile.mkdtemp(prefix="datalyst-sqlserver-tls-"))
    folder.chmod(0o755)
    for name, text in {
        "server.pem": ca.server.cert,
        "server.key": ca.server.key,
        "mssql.conf": MSSQL_CONF,
    }.items():
        (folder / name).write_text(text)
        (folder / name).chmod(0o644)
    name = f"dl-tls-mssql-{uuid.uuid4().hex[:8]}"
    try:
        _docker(
            "run",
            "-d",
            "--rm",
            "--platform",
            "linux/amd64",
            "--name",
            name,
            "-p",
            "127.0.0.1::1433",
            "-e",
            "ACCEPT_EULA=Y",
            "-e",
            f"MSSQL_SA_PASSWORD={PASSWORD}",
            "-v",
            f"{folder}:/certs:ro",
            "-v",
            f"{folder / 'mssql.conf'}:/var/opt/mssql/mssql.conf:ro",
            IMAGE,
        )
        port = int(_docker("port", name, "1433/tcp").splitlines()[0].rsplit(":", 1)[1])
        deadline = time.monotonic() + 180
        while True:
            try:
                _up(SqlServerTls(ca, port).url())
                break
            except Exception as e:  # noqa: BLE001 - keep waiting while it starts
                if time.monotonic() > deadline:
                    logs = _docker("logs", "--tail", "20", name)
                    raise RuntimeError(
                        f"SQL Server with TLS did not start: {e}\n{logs}"
                    )
                time.sleep(2)
        yield SqlServerTls(ca, port)
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)
        shutil.rmtree(folder, ignore_errors=True)
