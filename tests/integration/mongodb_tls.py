"""A MongoDB server with a certificate from a test CA that names only
``localhost``, and a user who signs in with a client certificate (X.509)."""

import os
import shutil
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import pytest
from pymongo import MongoClient
from pymongo.errors import PyMongoError

from tests.certs import TestCA, make_ca
from tests.integration.tls_servers import docker_available

IMAGE = os.getenv("DATALYST_TEST_TLS_MONGODB_IMAGE", "mongo:8.0")
PASSWORD = "Tls-test-1"


@dataclass
class MongoTls:
    ca: TestCA
    port: int
    only_tls: bool = True

    def url(self, host: str = "localhost", query: str = "", auth: str = "admin") -> str:
        login = f"admin:{PASSWORD}@" if auth == "admin" else auth
        source = "authSource=admin" if auth == "admin" else ""
        options = "&".join(part for part in (source, query) if part)
        return f"mongodb://{login}{host}:{self.port}/shop?{options}"


def _docker(*args: str) -> str:
    result = subprocess.run(
        ["docker", *args], capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise RuntimeError(f"docker {args[0]} failed: {result.stderr.strip()}")
    return result.stdout.strip()


@pytest.fixture(scope="session")
def mongodb_tls():
    if not docker_available():
        message = "Docker is needed to start the MongoDB with TLS."
        if os.getenv("DATALYST_TEST_REQUIRE_DATABASES"):
            pytest.fail(message)
        pytest.skip(message)
    ca = make_ca()
    folder = Path(tempfile.mkdtemp(prefix="datalyst-mongodb-tls-"))
    folder.chmod(0o755)
    for name, text in {
        "server.pem": ca.server.key + ca.server.cert,
        "ca.pem": ca.ca.cert,
    }.items():
        (folder / name).write_text(text)
        (folder / name).chmod(0o644)
    name = f"dl-tls-mongodb-{uuid.uuid4().hex[:8]}"
    try:
        _docker(
            *("run", "-d", "--rm", "--name", name, "-p", "127.0.0.1::27017"),
            *("-e", "MONGO_INITDB_ROOT_USERNAME=admin"),
            *("-e", f"MONGO_INITDB_ROOT_PASSWORD={PASSWORD}"),
            *("-v", f"{folder}:/certs:ro", IMAGE),
            *("--tlsMode", "requireTLS"),
            *("--tlsCertificateKeyFile", "/certs/server.pem"),
            *("--tlsCAFile", "/certs/ca.pem"),
            "--tlsAllowConnectionsWithoutCertificates",
        )
        shown = _docker("port", name, "27017/tcp").splitlines()[0]
        server = MongoTls(ca, int(shown.rsplit(":", 1)[1]))
        deadline = time.monotonic() + 90
        while True:
            client: MongoClient = MongoClient(
                server.url(),
                tls=True,
                tlsAllowInvalidCertificates=True,
                serverSelectionTimeoutMS=2000,
            )
            try:
                client.shop.orders.insert_one({"status": "paid"})
                client["$external"].command(
                    "createUser",
                    f"CN={ca.client_user}",
                    roles=[{"role": "read", "db": "shop"}],
                )
                break
            except PyMongoError as e:
                if time.monotonic() > deadline:
                    logs = _docker("logs", "--tail", "20", name)
                    raise RuntimeError(f"MongoDB did not start: {e}\n{logs}") from e
                time.sleep(0.5)
            finally:
                client.close()
        yield server
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)
        shutil.rmtree(folder, ignore_errors=True)
