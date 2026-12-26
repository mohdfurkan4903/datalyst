"""Integration test fixtures.

Everything runs on one Postgres (``docker compose up -d`` starts it). Each test
session creates throwaway databases on it: a metastore, and the ``shop`` and
``erp`` sample databases loaded from ``tests/fixtures``, each with a read-only
login like the one a real installation would use.

MySQL and SQL Server copies of ``shop`` are made the same way on the servers
``docker compose up -d`` starts (``DATALYST_TEST_MYSQL_URL`` and
``DATALYST_TEST_SQLSERVER_URL`` point elsewhere). The Oracle copy is a pair of
throwaway users: see ``oracle_shop.py`` (``DATALYST_TEST_ORACLE_URL``).

Set ``DATALYST_TEST_SOURCE_POSTGRES_URL`` to put the sample databases on another
Postgres server, such as an older or newer version, while the metastore stays
on the main one (it needs pgvector). CI does this for every supported version.
"""

import os
import uuid
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit, urlunsplit

import oracledb
import psycopg
import pymysql
import pytds
import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from psycopg import sql
from pymysql.constants import CLIENT

from datalyst.agent import AnalystAgent
from datalyst.api import build_services, create_app
from datalyst.catalog import SchemaCatalog
from datalyst.config import BootSettings
from datalyst.connectors import create_datasource
from datalyst.connectors.clickhouse import ClickHouseDataSource
from datalyst.connectors.mongodb import MongoDataSource
from datalyst.connectors.mysql import MySQLDataSource
from datalyst.connectors.oracle import OracleDataSource
from datalyst.connectors.postgres import PostgresDataSource
from datalyst.connectors.sqlserver import SqlServerDataSource
from datalyst.core.models import Role
from datalyst.metastore import Metastore
from datalyst.security import passwords
from datalyst.services import AnalystRegistry, AnalystService, ConfigService
from datalyst.sync import SourceSynchronizer
from tests.integration.api_client import (
    ADMIN_PASSWORD,
    ANALYST_PASSWORD,
    Replies,
    login,
)
from tests.integration.clickhouse_shop import admin_url as clickhouse_admin_url
from tests.integration.clickhouse_shop import clickhouse_shop_on
from tests.integration.clickhouse_shop import connect as clickhouse_connect
from tests.integration.mongodb_shop import admin_url as mongodb_admin_url
from tests.integration.mongodb_shop import connect as mongodb_connect
from tests.integration.mongodb_shop import mongodb_shop_on
from tests.integration.oracle_shop import admin_url as oracle_admin_url
from tests.integration.oracle_shop import connect as oracle_connect
from tests.integration.oracle_shop import oracle_shop_on
from tests.integration.sqlserver_tls import sqlserver_tls  # noqa: F401 - a fixture
from tests.integration.tls_servers import tls_servers  # noqa: F401 - a fixture

FIXTURES = Path(__file__).parents[1] / "fixtures"
DEFAULT_ADMIN_URL = "postgresql://datalyst:datalyst@localhost:5434/datalyst"
READ_ONLY_ROLE = "datalyst_test_ro"
READ_ONLY_PASSWORD = "datalyst_test_ro"
ROLE_LOCK = 4903
DEFAULT_MYSQL_ADMIN_URL = "mysql://root:datalyst@127.0.0.1:3307"
DEFAULT_SQLSERVER_ADMIN_URL = "sqlserver://sa:Datalyst-Passw0rd!@127.0.0.1:14330"
# SQL Server's default password policy wants length and mixed characters.
SQLSERVER_READ_ONLY_PASSWORD = "Datalyst-test-ro1!"


# How the fixtures of each database start; tests with none of these need Postgres.
OTHER_DATABASES = ("mysql", "sqlserver", "oracle", "clickhouse", "mongodb")


@pytest.fixture(scope="session", autouse=True)
def quick_password_hashes():
    """Hashing is slow by design, and nearly every API test creates two users.
    The unit tests check the real strength."""
    with pytest.MonkeyPatch.context() as patch:
        quick = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
        patch.setattr(passwords, "_hasher", quick)
        yield


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--databases",
        help="Only the tests that need these, such as mysql,mongodb. CI runs each "
        "database on its own machine.",
    )


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    chosen = config.getoption("--databases")
    if not chosen:
        return
    wanted = set(chosen.split(","))
    if unknown := wanted - {"postgres", *OTHER_DATABASES}:
        raise pytest.UsageError(f"--databases: unknown {', '.join(sorted(unknown))}")
    kept, left = [], []
    for item in items:
        (kept if database_of(item) in wanted else left).append(item)
    items[:] = kept
    config.hook.pytest_deselected(items=left)


def database_of(item: pytest.Item) -> str:
    names = getattr(item, "fixturenames", ())
    return next(
        (d for d in OTHER_DATABASES if any(n.startswith(f"{d}_") for n in names)),
        "postgres",
    )


def _unreachable(message: str) -> None:
    """Skip locally, but fail when the databases are required (as in CI), so a
    missing service can't turn into a green run with every test skipped."""
    if os.getenv("DATALYST_TEST_REQUIRE_DATABASES"):
        pytest.fail(message)
    pytest.skip(message)


@pytest.fixture(scope="session")
def admin_url() -> str:
    url = os.getenv("DATALYST_TEST_POSTGRES_URL", DEFAULT_ADMIN_URL)
    try:
        with psycopg.connect(url, autocommit=True, connect_timeout=2) as conn:
            conn.execute("SELECT 1")
    except psycopg.Error as e:
        _unreachable(
            f"Postgres not reachable at {url} ({e}). Run: docker compose up -d"
        )
    return url


def with_database(url: str, database: str, user: str | None = None) -> str:
    parts = urlsplit(url)
    netloc = parts.netloc
    if user is not None:
        netloc = f"{user}:{READ_ONLY_PASSWORD}@{parts.hostname}:{parts.port or 5432}"
    return urlunsplit(parts._replace(path=f"/{database}", netloc=netloc))


@pytest.fixture(scope="session")
def source_admin_url(admin_url) -> str:
    """The Postgres server that holds the sample databases Datalyst queries."""
    url = os.getenv("DATALYST_TEST_SOURCE_POSTGRES_URL")
    if not url:
        return admin_url
    try:
        with psycopg.connect(url, autocommit=True, connect_timeout=2) as conn:
            conn.execute("SELECT 1")
    except psycopg.Error as e:
        _unreachable(f"Source Postgres not reachable at {url} ({e}).")
    return url


def _database_factory(server_url: str):
    created: list[str] = []

    def create(prefix: str, fixture: str | None = None) -> str:
        name = f"datalyst_test_{prefix}_{uuid.uuid4().hex[:8]}"
        with psycopg.connect(server_url, autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        created.append(name)
        url = with_database(server_url, name)
        if fixture:
            with psycopg.connect(url, autocommit=True) as conn:
                conn.execute((FIXTURES / fixture).read_text())
                # Test processes running side by side share the read-only role. The
                # lock is per database, so it is taken on the one they all use.
                with psycopg.connect(server_url, autocommit=True) as shared:
                    shared.execute("SELECT pg_advisory_lock(%s)", (ROLE_LOCK,))
                    _grant_read_only(conn, name)
        return url

    def drop_all() -> None:
        with psycopg.connect(server_url, autocommit=True) as conn:
            for name in created:
                conn.execute(
                    sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                        sql.Identifier(name)
                    )
                )

    return create, drop_all


@pytest.fixture(scope="session")
def temporary_database(admin_url):
    """Throwaway databases on the main server (the metastore)."""
    create, drop_all = _database_factory(admin_url)
    yield create
    drop_all()


@pytest.fixture(scope="session")
def source_database(source_admin_url):
    """Throwaway sample databases on the server Datalyst reads from."""
    create, drop_all = _database_factory(source_admin_url)
    yield create
    drop_all()


def _grant_read_only(conn: psycopg.Connection, database: str) -> None:
    conn.execute(
        sql.SQL(
            "DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = {role}) "
            "THEN CREATE ROLE {ident} LOGIN PASSWORD {password}; END IF; END $$"
        ).format(
            role=sql.Literal(READ_ONLY_ROLE),
            ident=sql.Identifier(READ_ONLY_ROLE),
            password=sql.Literal(READ_ONLY_PASSWORD),
        )
    )
    role = sql.Identifier(READ_ONLY_ROLE)
    for statement in (
        "GRANT CONNECT ON DATABASE {db} TO {role}",
        "GRANT USAGE ON SCHEMA public TO {role}",
        "GRANT SELECT ON ALL TABLES IN SCHEMA public TO {role}",
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO {role}",
        "ALTER ROLE {role} SET default_transaction_read_only = on",
    ):
        conn.execute(sql.SQL(statement).format(db=sql.Identifier(database), role=role))
    conn.execute("ANALYZE")


@pytest.fixture(scope="session")
def shop_owner_url(source_database) -> str:
    return source_database("shop", "shop.sql")


@pytest.fixture(scope="session")
def database_url(shop_owner_url) -> str:
    """Read-only login to the shop sample database."""
    return with_database(
        shop_owner_url, urlsplit(shop_owner_url).path.lstrip("/"), READ_ONLY_ROLE
    )


@pytest.fixture
def datasource(database_url):
    with PostgresDataSource(database_url, timeout_seconds=2, max_rows=50) as ds:
        yield ds


@pytest.fixture
def shop_admin(shop_owner_url):
    with psycopg.connect(shop_owner_url, autocommit=True) as conn:
        yield conn


@pytest.fixture(scope="session")
def warehouse_url(source_database) -> str:
    """Read-only login to the messy ERP sample database."""
    owner = source_database("erp", "erp.sql")
    return with_database(owner, urlsplit(owner).path.lstrip("/"), READ_ONLY_ROLE)


@pytest.fixture
def warehouse(warehouse_url):
    with PostgresDataSource(warehouse_url, timeout_seconds=10) as ds:
        yield ds


@pytest.fixture(scope="session")
def metastore_url(temporary_database) -> str:
    return temporary_database("meta")


@pytest.fixture
def metastore(metastore_url):
    with Metastore.connect(metastore_url) as store:
        store.migrate()
        with store.pool.connection() as conn:
            conn.execute(
                "TRUNCATE data_sources, sync_workers, users, user_groups, llm_usage, "
                "settings, audit_log "
                "RESTART IDENTITY CASCADE"
            )
            conn.execute("UPDATE settings_version SET version = 0")
        yield store


def _mysql_connect(url: str, database: str | None = None) -> pymysql.Connection:
    parts = urlsplit(url)
    return pymysql.connect(
        host=parts.hostname,
        port=parts.port or 3306,
        user=parts.username,
        password=parts.password,
        database=database,
        autocommit=True,
        connect_timeout=2,
        client_flag=CLIENT.MULTI_STATEMENTS,
    )


@pytest.fixture(scope="session")
def mysql_admin_url() -> str:
    url = os.getenv("DATALYST_TEST_MYSQL_URL", DEFAULT_MYSQL_ADMIN_URL)
    try:
        _mysql_connect(url).close()
    except pymysql.MySQLError as e:
        _unreachable(f"MySQL not reachable at {url} ({e}). Run: docker compose up -d")
    return url


@pytest.fixture(scope="session")
def mysql_shop(mysql_admin_url):
    """Owner and read-only logins to a MySQL copy of the shop sample database."""
    name = f"datalyst_test_shop_{uuid.uuid4().hex[:8]}"
    admin = _mysql_connect(mysql_admin_url)
    cur = admin.cursor()
    cur.execute(f"CREATE DATABASE `{name}`")
    cur.execute(f"USE `{name}`")
    # The sample rows come from recursive CTEs, deeper than the default limit,
    # which MySQL and MariaDB name differently.
    cur.execute("SELECT VERSION()")
    if "mariadb" in cur.fetchone()[0].lower():
        cur.execute("SET SESSION max_recursive_iterations = 5000")
    else:
        cur.execute("SET SESSION cte_max_recursion_depth = 5000")
    cur.execute((FIXTURES / "shop_mysql.sql").read_text())
    while cur.nextset():
        pass
    cur.execute(
        f"CREATE USER IF NOT EXISTS '{READ_ONLY_ROLE}'@'%' "
        f"IDENTIFIED BY '{READ_ONLY_PASSWORD}'"
    )
    cur.execute(f"GRANT SELECT ON `{name}`.* TO '{READ_ONLY_ROLE}'@'%'")
    parts = urlsplit(mysql_admin_url)
    host = f"{parts.hostname}:{parts.port}"
    yield {
        "database": name,
        "owner": f"mysql://{parts.username}:{parts.password}@{host}/{name}",
        "read_only": f"mysql://{READ_ONLY_ROLE}:{READ_ONLY_PASSWORD}@{host}/{name}",
        "admin": admin,
    }
    cur.execute(f"DROP DATABASE IF EXISTS `{name}`")
    admin.close()


@pytest.fixture
def mysql_source(mysql_shop):
    with MySQLDataSource(
        mysql_shop["read_only"], timeout_seconds=2, max_rows=50
    ) as source:
        yield source


def sqlserver_connect(url: str, database: str | None = None) -> pytds.Connection:
    parts = urlsplit(url)
    return pytds.connect(
        dsn=parts.hostname,
        port=parts.port or 1433,
        user=parts.username,
        password=unquote(parts.password or ""),
        database=database or "master",
        autocommit=True,
        login_timeout=5,
    )


def sqlserver_batches(script: str) -> list[str]:
    """A script's batches, split on GO lines as sqlcmd does."""
    batches, current = [], []
    for line in script.splitlines():
        if line.strip().upper() == "GO":
            batches.append("\n".join(current))
            current = []
        else:
            current.append(line)
    batches.append("\n".join(current))
    return [b for b in batches if b.strip()]


@pytest.fixture(scope="session")
def sqlserver_admin_url() -> str:
    url = os.getenv("DATALYST_TEST_SQLSERVER_URL", DEFAULT_SQLSERVER_ADMIN_URL)
    try:
        sqlserver_connect(url).close()
    except (pytds.Error, OSError) as e:
        _unreachable(
            f"SQL Server not reachable at {url} ({e}). Run: docker compose up -d"
        )
    return url


@pytest.fixture(scope="session")
def sqlserver_shop(sqlserver_admin_url):
    """Owner and read-only logins to a SQL Server copy of the shop database."""
    name = f"datalyst_test_shop_{uuid.uuid4().hex[:8]}"
    login_name = f"datalyst_ro_{uuid.uuid4().hex[:8]}"
    admin = sqlserver_connect(sqlserver_admin_url)
    cur = admin.cursor()
    cur.execute(f"CREATE DATABASE [{name}]")
    owner = sqlserver_connect(sqlserver_admin_url, name)
    owner_cur = owner.cursor()
    for batch in sqlserver_batches((FIXTURES / "shop_sqlserver.sql").read_text()):
        owner_cur.execute(batch)
    cur.execute(
        f"CREATE LOGIN [{login_name}] WITH PASSWORD = '{SQLSERVER_READ_ONLY_PASSWORD}'"
    )
    owner_cur.execute(f"CREATE USER [{login_name}] FOR LOGIN [{login_name}]")
    owner_cur.execute(f"ALTER ROLE db_datareader ADD MEMBER [{login_name}]")
    parts = urlsplit(sqlserver_admin_url)
    host = f"{parts.hostname}:{parts.port}"
    yield {
        "database": name,
        "login": login_name,
        "owner": f"sqlserver://{parts.username}:{quote(unquote(parts.password or ''))}"
        f"@{host}/{name}",
        "read_only": f"sqlserver://{login_name}:"
        f"{quote(SQLSERVER_READ_ONLY_PASSWORD)}@{host}/{name}",
        "admin": owner,
    }
    owner.close()
    cur.execute(f"ALTER DATABASE [{name}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE")
    cur.execute(f"DROP DATABASE [{name}]")
    cur.execute(f"DROP LOGIN [{login_name}]")
    admin.close()


@pytest.fixture
def sqlserver_source(sqlserver_shop):
    with SqlServerDataSource(
        sqlserver_shop["read_only"], timeout_seconds=3, max_rows=50
    ) as source:
        yield source


@pytest.fixture(scope="session")
def oracle_shop():
    """The shop sample as an Oracle schema, with a read-only user."""
    url = oracle_admin_url()
    try:
        oracle_connect(url).close()
    except (oracledb.Error, OSError) as e:
        _unreachable(f"Oracle not reachable at {url} ({e}). Run: docker compose up -d")
    with oracle_shop_on(url) as shop:
        yield shop


@pytest.fixture
def oracle_source(oracle_shop):
    with OracleDataSource(oracle_shop.url(), timeout_seconds=3, max_rows=50) as source:
        yield source


@pytest.fixture(scope="session")
def clickhouse_shop():
    """The shop sample as two ClickHouse databases, with a read-only user."""
    url = clickhouse_admin_url()
    try:
        clickhouse_connect(url).close()
    except Exception as e:  # noqa: BLE001 - whatever the driver raises
        _unreachable(
            f"ClickHouse not reachable at {url} ({e}). Run: docker compose up -d"
        )
    with clickhouse_shop_on(url) as shop:
        yield shop


@pytest.fixture
def clickhouse_source(clickhouse_shop):
    with ClickHouseDataSource(
        clickhouse_shop.url(),
        timeout_seconds=3,
        max_rows=50,
        include_schemas=[clickhouse_shop.name, clickhouse_shop.ops],
    ) as source:
        yield source


@pytest.fixture(scope="session")
def mongodb_shop():
    """The shop sample as two MongoDB databases, with a read-only user."""
    url = mongodb_admin_url()
    try:
        mongodb_connect(url).close()
    except Exception as e:  # noqa: BLE001 - whatever the driver raises
        _unreachable(f"MongoDB not reachable at {url} ({e}). Run: docker compose up -d")
    with mongodb_shop_on(url) as shop:
        yield shop


@pytest.fixture
def mongodb_source(mongodb_shop):
    with MongoDataSource(
        mongodb_shop.url(),
        timeout_seconds=3,
        max_rows=50,
        include_schemas=[mongodb_shop.name, mongodb_shop.ops],
    ) as source:
        yield source


# The API under test, with a scripted model and two users ---------------------


@pytest.fixture
def replies():
    return Replies()


@pytest.fixture
def files_dir(tmp_path):
    return tmp_path / "files"


@pytest.fixture
def config(metastore, files_dir):
    environ = {
        "DATALYST__FILES__DIR": str(files_dir),
        "DATALYST__FILES__MAX_UPLOAD_MB": "1",
        "DATALYST__MEMORY__MAX_ITEMS": "3",
        "DATALYST__FILES__MAX_USER_SOURCES": "2",
    }
    return ConfigService(metastore, environ=environ, refresh_seconds=0)


@pytest.fixture
def api(metastore, config, database_url, replies):
    boot = BootSettings(_env_file=None)

    def factory(source):
        datasource = create_datasource(
            metastore.sources.connection(source.id),
            config.current(),
            source.include_schemas,
        )
        synchronizer = SourceSynchronizer(
            metastore.catalog, metastore.sources, source.id, datasource
        )
        catalog = SchemaCatalog(metastore.catalog, source.id, synchronizer)
        return AnalystService(
            datasource, catalog, AnalystAgent(replies.llm, datasource)
        )

    registry = AnalystRegistry(metastore, factory, settings_version=config.version)
    services = build_services(boot, metastore, config, registry)
    services.questions.routing.model = lambda: replies.llm
    services.auth.create_user("admin@example.com", ADMIN_PASSWORD, "Ada", Role.ADMIN)
    services.auth.create_user("analyst@example.com", ANALYST_PASSWORD, "Ann")
    with TestClient(create_app(services)) as client:
        client.database_url = database_url
        yield client
    registry.close()


@pytest.fixture
def admin(api):
    return login(api, "admin@example.com", ADMIN_PASSWORD)


@pytest.fixture
def analyst(api):
    return login(api, "analyst@example.com", ANALYST_PASSWORD)


@pytest.fixture
def other(api, admin):
    created = api.post(
        "/api/users",
        headers=admin,
        json={
            "email": "other@example.com",
            "password": "other-password-123",
            "name": "Olu",
        },
    )
    assert created.status_code == 201, created.text
    return login(api, "other@example.com", "other-password-123")


@pytest.fixture
def shop(api, admin):
    response = api.post(
        "/api/sources", headers=admin, json={"name": "shop", "url": api.database_url}
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


@pytest.fixture
def traced(metastore):
    """Record traces straight into the metastore while a test runs."""
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor

    from datalyst import telemetry
    from datalyst.telemetry.store import MetastoreSpanExporter

    telemetry.configure(
        "datalyst-api",
        processors=[SimpleSpanProcessor(MetastoreSpanExporter(metastore.traces))],
        otlp=False,
    )
    yield metastore.traces
    telemetry.shutdown()
