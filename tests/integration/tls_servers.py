"""Database servers with TLS set up the way production ones are, in Docker.

- PostgreSQL 16 with a certificate from a test CA: password logins only over
  TLS, and ``certuser`` signs in with a client certificate (``cert`` auth).
- MySQL 8.4 with the same CA; ``certuser`` must present a client certificate
  (``REQUIRE X509``).
- MariaDB 11.4 started without TLS, to prove "require" refuses such a server.

The server certificates name only ``localhost``: connecting to 127.0.0.1
with host name checking must fail, while checking the CA alone passes.
"""

import os
import shutil
import subprocess
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import psycopg
import pymysql
import pytest

from tests.certs import TestCA, make_ca

PASSWORD = "tls-test-pass"
POSTGRES_IMAGE = os.getenv("DATALYST_TEST_TLS_POSTGRES_IMAGE", "postgres:16")
MYSQL_IMAGE = os.getenv("DATALYST_TEST_TLS_MYSQL_IMAGE", "mysql:8.4")
MARIADB_IMAGE = os.getenv("DATALYST_TEST_TLS_MARIADB_IMAGE", "mariadb:11.4")

PG_HBA = """\
local   all       all                 trust
hostssl all       certuser  all       cert
hostssl all       all       all       scram-sha-256
hostnossl all     plain     all       scram-sha-256
"""
PG_INIT = f"""\
CREATE USER certuser;
CREATE USER plain PASSWORD '{PASSWORD}';
"""
MYSQL_INIT = f"""\
CREATE USER 'certuser'@'%' IDENTIFIED BY '{PASSWORD}' REQUIRE X509;
GRANT SELECT ON mysql.* TO 'certuser'@'%';
"""


@dataclass
class TlsServers:
    ca: TestCA
    postgres_port: int
    mysql_port: int
    mariadb_port: int

    def postgres_url(self, user: str = "datalyst", host: str = "localhost") -> str:
        auth = user if user == "certuser" else f"{user}:{PASSWORD}"
        return f"postgresql://{auth}@{host}:{self.postgres_port}/postgres"

    def mysql_url(
        self, user: str = "root", host: str = "localhost", port: int | None = None
    ) -> str:
        return f"mysql://{user}:{PASSWORD}@{host}:{port or self.mysql_port}/mysql"


def docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    return (
        subprocess.run(["docker", "info"], capture_output=True, check=False).returncode
        == 0
    )


def _run(*args: str) -> str:
    result = subprocess.run(
        ["docker", *args], capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"docker {' '.join(args[:3])}… failed: {result.stderr.strip()}"
        )
    return result.stdout.strip()


def _port(name: str, inner: int) -> int:
    return int(_run("port", name, f"{inner}/tcp").splitlines()[0].rsplit(":", 1)[1])


def _write(folder: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = folder / name
        path.write_text(text)
        path.chmod(0o644)  # readable by the server user inside the container


def _wait(check, what: str, seconds: float = 90) -> None:
    deadline = time.monotonic() + seconds
    last: Exception | None = None
    while time.monotonic() < deadline:
        try:
            check()
            return
        except Exception as e:  # noqa: BLE001 - keep waiting for any failure
            last = e
            time.sleep(1)
    raise RuntimeError(f"{what} did not start: {last}")


def start() -> tuple[TlsServers, list[str], Path]:
    ca = make_ca()
    folder = Path(tempfile.mkdtemp(prefix="datalyst-tls-servers-"))
    folder.chmod(0o755)
    _write(
        folder,
        {
            "ca.pem": ca.ca.cert,
            "server.pem": ca.server.cert,
            "server.key": ca.server.key,
            "pg_hba.conf": PG_HBA,
            "pg_init.sql": PG_INIT,
            "mysql_init.sql": MYSQL_INIT,
        },
    )
    tag = uuid.uuid4().hex[:8]
    names = [f"dl-tls-pg-{tag}", f"dl-tls-mysql-{tag}", f"dl-tls-maria-{tag}"]
    pg, mysql, maria = names
    commands = [
        (
            "run",
            "-d",
            "--rm",
            "--name",
            pg,
            "-p",
            "127.0.0.1::5432",
            "-e",
            "POSTGRES_USER=datalyst",
            "-e",
            f"POSTGRES_PASSWORD={PASSWORD}",
            "-v",
            f"{folder}:/certs:ro",
            "-v",
            f"{folder / 'pg_init.sql'}:/docker-entrypoint-initdb.d/init.sql:ro",
            "--entrypoint",
            "bash",
            POSTGRES_IMAGE,
            "-c",
            (
                "mkdir -p /tls && cp /certs/ca.pem /certs/server.pem /certs/server.key "
                "/certs/pg_hba.conf /tls/ && chown -R postgres /tls && chmod 600 "
                "/tls/server.key && exec docker-entrypoint.sh postgres -c ssl=on "
                "-c ssl_cert_file=/tls/server.pem -c ssl_key_file=/tls/server.key "
                "-c ssl_ca_file=/tls/ca.pem -c hba_file=/tls/pg_hba.conf"
            ),
        ),
        (
            "run",
            "-d",
            "--rm",
            "--name",
            mysql,
            "-p",
            "127.0.0.1::3306",
            "-e",
            f"MYSQL_ROOT_PASSWORD={PASSWORD}",
            "-v",
            f"{folder}:/tls:ro",
            "-v",
            f"{folder / 'mysql_init.sql'}:/docker-entrypoint-initdb.d/init.sql:ro",
            MYSQL_IMAGE,
            "--ssl-ca=/tls/ca.pem",
            "--ssl-cert=/tls/server.pem",
            "--ssl-key=/tls/server.key",
        ),
        (
            "run",
            "-d",
            "--rm",
            "--name",
            maria,
            "-p",
            "127.0.0.1::3306",
            "-e",
            f"MARIADB_ROOT_PASSWORD={PASSWORD}",
            MARIADB_IMAGE,
            "--skip-ssl",
        ),
    ]
    try:
        # Together: each may have to download its image first.
        with ThreadPoolExecutor() as pool:
            list(pool.map(lambda command: _run(*command), commands))
        servers = TlsServers(
            ca, _port(pg, 5432), _port(mysql, 3306), _port(maria, 3306)
        )

        def postgres_up() -> None:
            with psycopg.connect(
                servers.postgres_url(), sslmode="require", connect_timeout=2
            ) as conn:
                conn.execute(
                    "SELECT 1 FROM pg_roles WHERE rolname = 'plain'"
                ).fetchone()[0]

        def mysql_up(port: int) -> None:
            conn = pymysql.connect(
                host="127.0.0.1",
                port=port,
                user="root",
                password=PASSWORD,
                connect_timeout=2,
            )
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
            conn.close()

        _wait(postgres_up, "PostgreSQL with TLS")
        _wait(lambda: mysql_up(servers.mysql_port), "MySQL with TLS", 150)
        _wait(lambda: mysql_up(servers.mariadb_port), "MariaDB without TLS", 150)
        # MySQL runs the init script before its final start; make sure it ran.
        _wait(
            lambda: _mysql_user_exists(servers.mysql_port, "certuser"),
            "MySQL test users",
        )
    except Exception:
        stop(names, folder)
        raise
    return servers, names, folder


def _mysql_user_exists(port: int, user: str) -> None:
    conn = pymysql.connect(host="127.0.0.1", port=port, user="root", password=PASSWORD)
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM mysql.user WHERE user = %s", (user,))
        assert cur.fetchone()
    conn.close()


def stop(names: list[str], folder: Path) -> None:
    for name in names:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)
    shutil.rmtree(folder, ignore_errors=True)


@pytest.fixture(scope="session")
def tls_servers():
    if not docker_available():
        message = "Docker is needed to start the TLS database servers."
        if os.getenv("DATALYST_TEST_REQUIRE_DATABASES"):
            pytest.fail(message)
        pytest.skip(message)
    servers, names, folder = start()
    yield servers
    stop(names, folder)
