"""The shop sample database on a ClickHouse server: two throwaway databases and
a user who may only read them."""

import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlsplit

from clickhouse_connect.driver import Client, create_client

FIXTURE = Path(__file__).parents[1] / "fixtures" / "shop_clickhouse.sql"
DEFAULT_ADMIN_URL = "clickhouse://datalyst:datalyst@127.0.0.1:18123"
PASSWORD = "Datalyst_ro1"


def admin_url() -> str:
    return os.getenv("DATALYST_TEST_CLICKHOUSE_URL", DEFAULT_ADMIN_URL)


def connect(url: str) -> Client:
    parts = urlsplit(url)
    return create_client(
        host=parts.hostname,
        port=parts.port,
        username=unquote(parts.username or ""),
        password=unquote(parts.password or ""),
        connect_timeout=5,
        autogenerate_session_id=False,
    )


@dataclass
class ClickHouseShop:
    host: str
    port: int
    name: str
    ops: str
    reader: str
    admin: Client

    def url(
        self, user: str | None = None, password: str = PASSWORD, database: str = ""
    ) -> str:
        return (
            f"clickhouse://{user or self.reader}:{password}@{self.host}:{self.port}"
            f"/{database or self.name}"
        )


@contextmanager
def clickhouse_shop_on(url: str) -> Iterator[ClickHouseShop]:
    tag = uuid.uuid4().hex[:8]
    admin, parts = connect(url), urlsplit(url)
    shop = ClickHouseShop(
        host=parts.hostname or "",
        port=parts.port or 8123,
        name=f"dl_shop_{tag}",
        ops=f"dl_ops_{tag}",
        reader=f"dl_ro_{tag}",
        admin=admin,
    )
    try:
        for database in (shop.name, shop.ops):
            admin.command(f"CREATE DATABASE {database}")
        # Old versions must still be there when the tests look.
        script = FIXTURE.read_text().format(shop=shop.name, ops=shop.ops)
        for statement in script.split("\n/\n"):
            if statement.strip():
                admin.command(statement)
        admin.command(f"SYSTEM STOP MERGES {shop.name}.customers")
        admin.command(f"CREATE USER {shop.reader} IDENTIFIED BY '{PASSWORD}'")
        for database in (shop.name, shop.ops):
            admin.command(f"GRANT SELECT ON {database}.* TO {shop.reader}")
        yield shop
    finally:
        admin.command(f"DROP USER IF EXISTS {shop.reader}")
        for database in (shop.name, shop.ops):
            admin.command(f"DROP DATABASE IF EXISTS {database}")
        admin.close()
