"""The shop sample database on an Oracle server: two throwaway users (an Oracle
schema is a user) and a read-only user who may only read their tables."""

import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlsplit

import oracledb

FIXTURE = Path(__file__).parents[1] / "fixtures" / "shop_oracle.sql"
DEFAULT_ADMIN_URL = "oracle://system:datalyst@127.0.0.1:15210/FREEPDB1"
PASSWORD = "Datalyst_ro1"
TABLES = ("CUSTOMERS", "PRODUCTS", "ORDERS", "ORDER_ITEMS", "VISITS", "CUSTOMER_ORDERS")


def admin_url() -> str:
    return os.getenv("DATALYST_TEST_ORACLE_URL", DEFAULT_ADMIN_URL)


def connect(url: str) -> oracledb.Connection:
    parts = urlsplit(url)
    conn = oracledb.connect(
        user=unquote(parts.username or ""),
        password=unquote(parts.password or ""),
        host=parts.hostname,
        port=parts.port,
        service_name=parts.path.lstrip("/"),
        tcp_connect_timeout=5,
    )
    conn.autocommit = True
    return conn


@dataclass
class OracleShop:
    server: str  # host:port/service
    owner: str  # the schema's name
    ops: str  # a second schema, in mixed case
    reader: str
    admin: oracledb.Connection

    def url(self, user: str | None = None, password: str = PASSWORD) -> str:
        return f"oracle://{user or self.reader}:{password}@{self.server}"


@contextmanager
def oracle_shop_on(url: str) -> Iterator[OracleShop]:
    tag = uuid.uuid4().hex[:8].upper()
    admin = connect(url)
    parts = urlsplit(url)
    shop = OracleShop(
        server=f"{parts.hostname}:{parts.port}{parts.path}",
        owner=f"DL_SHOP_{tag}",
        ops=f"Dl Ops {tag}",
        reader=f"DL_RO_{tag}",
        admin=admin,
    )
    cur = admin.cursor()
    try:
        for user in (shop.owner, shop.ops):
            cur.execute(
                f'CREATE USER "{user}" IDENTIFIED BY {PASSWORD} '
                "DEFAULT TABLESPACE users QUOTA UNLIMITED ON users"
            )
        cur.execute(f'GRANT CREATE SESSION, CREATE TABLE TO "{shop.owner}"')
        script = FIXTURE.read_text().format(shop=shop.owner, ops=shop.ops)
        for statement in script.split("\n/\n"):
            if statement.strip():
                cur.execute(statement)
        cur.execute(f'CREATE USER "{shop.reader}" IDENTIFIED BY {PASSWORD}')
        cur.execute(f'GRANT CREATE SESSION TO "{shop.reader}"')
        for table in TABLES:
            cur.execute(f'GRANT SELECT ON {shop.owner}.{table} TO "{shop.reader}"')
        cur.execute(f'GRANT SELECT ON "{shop.ops}"."Targets" TO "{shop.reader}"')
        cur.callproc("DBMS_STATS.GATHER_SCHEMA_STATS", [f'"{shop.owner}"'])
        yield shop
    finally:
        for user in (shop.reader, shop.owner, shop.ops):
            try:
                cur.execute(f'DROP USER "{user}" CASCADE')
            except oracledb.DatabaseError:
                pass  # never created, or a session is still closing
        admin.close()
