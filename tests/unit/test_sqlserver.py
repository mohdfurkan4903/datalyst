import datetime
import ipaddress

import pytds.tls
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from datalyst.connectors.cloud_auth import AZURE_SQL_SCOPE, sql_server_token_source
from datalyst.connectors.sqlserver import (
    SqlServerDataSource,
    SqlServerQueryValidator,
    connection,
    tls,
)
from datalyst.connectors.sqlserver.address import parse_address
from datalyst.connectors.sqlserver.catalog_queries import table_filter
from datalyst.connectors.sqlserver.errors import server_text
from datalyst.connectors.sqlserver.introspection import column_type
from datalyst.connectors.sqlserver.profiling import quote, sample_rows_sql
from datalyst.core.connection import CloudAuth, ConnectionSettings, TlsMode
from datalyst.core.exceptions import (
    ConfigurationError,
    QueryExecutionError,
    UnsafeQueryError,
)
from datalyst.core.models import TableKind, TableRef
from tests.certs import make_ca
from tests.unit.test_cloud_auth import _fake_azure

# Addresses -------------------------------------------------------------------


def test_address_parts():
    c = parse_address("sqlserver://ann:p%40ss@db.corp:1500/Sales%20DB")
    assert (c.host, c.port, c.user, c.password, c.database) == (
        "db.corp",
        1500,
        "ann",
        "p@ss",
        "Sales DB",
    )
    assert c.tls_mode is None
    assert parse_address("mssql://u@h").port == 1433
    assert parse_address("mssql://u@h").database is None


def test_a_named_instance_is_found_by_the_browser_unless_a_port_is_given():
    named = parse_address("sqlserver://u@h/db?instance=SQLEXPRESS")
    assert (named.port, named.instance) == (None, "SQLEXPRESS")
    assert parse_address("sqlserver://u@h:1501/db?instance=X").port == 1501


@pytest.mark.parametrize(
    ("query", "mode"),
    [
        ("sslmode=verify-full", TlsMode.VERIFY_FULL),
        ("ssl-mode=require", TlsMode.REQUIRE),
        ("Encrypt=yes", TlsMode.VERIFY_FULL),
        ("encrypt=true&TrustServerCertificate=yes", TlsMode.REQUIRE),
        ("Encrypt=Mandatory&trustServerCertificate=true", TlsMode.REQUIRE),
        ("Encrypt=no", TlsMode.PREFER),
        ("encrypt=optional", TlsMode.PREFER),
        ("TrustServerCertificate=yes", None),
    ],
)
def test_tls_modes_in_the_address(query, mode):
    assert parse_address(f"sqlserver://u@h/db?{query}").tls_mode == mode


def test_unsupported_address_options_are_explained():
    with pytest.raises(ConfigurationError, match="strict"):
        parse_address("sqlserver://u@h/db?Encrypt=strict")
    with pytest.raises(ConfigurationError, match="Encrypt value"):
        parse_address("sqlserver://u@h/db?Encrypt=maybe")
    with pytest.raises(ConfigurationError, match="sslmode"):
        parse_address("sqlserver://u@h/db?sslmode=sometimes")
    with pytest.raises(ConfigurationError, match="Windows"):
        parse_address("sqlserver://CORP%5Cann:pw@h/db")


def test_host_name_in_certificate():
    c = parse_address("sqlserver://u@10.0.0.5/db?HostNameInCertificate=sql.corp")
    assert c.certificate_host == "sql.corp"


# Settings checked before any connection ------------------------------------


def _source(**parts) -> SqlServerDataSource:
    return SqlServerDataSource(ConnectionSettings(url="sqlserver://u:p@h/db", **parts))


def test_client_certificates_are_refused():
    ca = make_ca()
    with pytest.raises(ConfigurationError, match="client certificates"):
        _source(tls={"client_cert": ca.client.cert, "client_key": ca.client.key})


def test_cloud_sign_in_is_azure_only():
    with pytest.raises(ConfigurationError, match="AWS RDS"):
        _source(cloud_auth={"provider": "aws", "region": "us-east-1"})
    with pytest.raises(ConfigurationError, match="Google Cloud SQL"):
        _source(cloud_auth={"provider": "gcp"})


def test_azure_sql_uses_its_own_token_scope(monkeypatch):
    calls = _fake_azure(monkeypatch)
    token = sql_server_token_source(CloudAuth(provider="azure"))
    assert token() == "entra-1"
    assert token() == "entra-1"  # cached
    assert calls == [AZURE_SQL_SCOPE]


def test_a_tls_context_is_registered_and_released():
    source = _source(tls={"mode": "require"})
    key = source._opener.tls_key
    assert key in tls._contexts
    # python-tds asks for its context by this name.
    assert pytds.tls.create_context(key) is tls._contexts[key]
    source.close()
    assert key not in tls._contexts
    assert _source(tls={"mode": "disable"})._opener.tls_key is None


def test_a_bad_ca_is_reported():
    with pytest.raises(ConfigurationError, match="PEM"):
        _source(
            tls={
                "mode": "verify-ca",
                "ca_cert": "-----BEGIN CERTIFICATE-----\nnope\n-----END CERTIFICATE-----\n",
            }
        )


# Certificate names ----------------------------------------------------------


def _cert(common_name: str, dns: tuple[str, ...] = (), ips: tuple[str, ...] = ()):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])
    now = datetime.datetime.now(datetime.UTC)
    builder = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(now)
        .not_valid_after(now + datetime.timedelta(days=1))
    )
    names = [x509.DNSName(d) for d in dns] + [
        x509.IPAddress(ipaddress.ip_address(i)) for i in ips
    ]
    if names:
        builder = builder.add_extension(x509.SubjectAlternativeName(names), False)
    return builder.sign(key, hashes.SHA256())


@pytest.mark.parametrize(
    ("dns", "host", "ok"),
    [
        (("db.corp.example",), "db.corp.example", True),
        (("db.corp.example",), "DB.Corp.Example.", True),
        (("db.corp.example",), "other.corp.example", False),
        (("*.database.windows.net",), "srv.database.windows.net", True),
        (("*.database.windows.net",), "a.b.database.windows.net", False),
        (("*.database.windows.net",), "database.windows.net", False),
        (("*.com",), "evil.com", False),
        (("d*.corp.example",), "db.corp.example", False),
        (("Server1",), "server1", True),
        (("Server1",), "erver1", False),
    ],
)
def test_dns_names(dns, host, ok):
    assert tls.matches_hostname(_cert("ignored", dns), host) is ok


def test_ip_addresses_match_only_ip_entries():
    cert = _cert("10.0.0.5", ("db.corp",), ("10.0.0.5",))
    assert tls.matches_hostname(cert, "10.0.0.5")
    assert not tls.matches_hostname(_cert("10.0.0.5"), "10.0.0.5")
    assert not tls.matches_hostname(cert, "10.0.0.6")


def test_common_name_counts_only_without_dns_names():
    assert tls.matches_hostname(_cert("sql01.corp"), "sql01.corp")
    assert not tls.matches_hostname(_cert("sql01.corp", ("other.corp",)), "sql01.corp")


# Queries ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "query",
    [
        "UPDATE dbo.t SET a = 1",
        "SELECT * INTO dbo.copy FROM dbo.t",
        "EXEC sp_who",
        "SELECT * FROM OPENROWSET(BULK 'C:/x', SINGLE_CLOB) AS x",
        "SELECT * FROM OPENQUERY(srv, 'SELECT 1')",
        "SELECT * FROM OPENDATASOURCE('MSOLEDBSQL', 'Server=x').db.dbo.t",
        "SELECT NEXT VALUE FOR dbo.seq",
        "SELECT * FROM srv.db.dbo.t",
        "SELECT * FROM dbo.t WITH (UPDLOCK)",
        "SELECT * FROM dbo.t WITH (NOLOCK, HOLDLOCK)",
        "SELECT xp_cmdshell('dir')",
        "SELECT 1; SELECT 2",
        "DECLARE @a int = 1; SELECT @a",
        "BACKUP DATABASE x TO DISK = 'y'",
        "WAITFOR DELAY '00:00:05'",
        "TRUNCATE TABLE dbo.t",
        "GRANT SELECT ON dbo.t TO public",
    ],
)
def test_unsafe_queries_are_refused(query):
    with pytest.raises(UnsafeQueryError):
        SqlServerQueryValidator().validate(query)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT TOP (5) * FROM dbo.t ORDER BY id DESC",
        "SELECT * FROM dbo.t WITH (NOLOCK)",
        "WITH c AS (SELECT 1 AS a) SELECT * FROM c",
        "SELECT [a b] FROM [x].[y z] OUTER APPLY (SELECT TOP 1 * FROM dbo.u) AS u",
        "SELECT STRING_AGG(name, ',') WITHIN GROUP (ORDER BY name) FROM dbo.t",
        "SELECT TRY_CONVERT(date, d, 103), DATEADD(day, 1, GETDATE()) FROM dbo.t",
        "SELECT * FROM dbo.t ORDER BY id OFFSET 10 ROWS FETCH NEXT 5 ROWS ONLY",
    ],
)
def test_read_only_queries_pass(query):
    assert SqlServerQueryValidator().validate(query + ";") == query


def test_a_name_may_spell_out_the_connected_database():
    validator = SqlServerQueryValidator(database="Sales")
    # Case-insensitive, like SQL Server identifiers.
    assert (
        validator.validate("SELECT * FROM sales.dbo.t") == "SELECT * FROM sales.dbo.t"
    )


@pytest.mark.parametrize(
    "query",
    [
        # Another database on the same server.
        "SELECT * FROM payroll.dbo.salaries",
        "SELECT * FROM payroll..salaries",
        "SELECT * FROM [payroll].[dbo].[salaries]",
        "SELECT a.x FROM sales.dbo.t a JOIN payroll.dbo.salaries b ON 1 = 1",
        # The system catalog: login hashes, the transaction log, the filesystem.
        "SELECT * FROM sys.sql_logins",
        "SELECT * FROM sys.server_principals",
        "SELECT * FROM sys.fn_dblog(NULL, NULL)",
        "SELECT * FROM fn_dblog(NULL, NULL)",
        "SELECT * FROM sys.dm_os_enumerate_filesystem('/', '*')",
        "SELECT * FROM sys.dm_os_file_exists('/etc/passwd')",
    ],
)
def test_other_databases_and_the_system_catalog_are_refused(query):
    with pytest.raises(UnsafeQueryError):
        SqlServerQueryValidator(database="sales").validate(query)


# SQL building ----------------------------------------------------------------


def test_identifiers_are_quoted():
    assert quote("a]b") == "[a]]b]"
    query, params = sample_rows_sql(
        TableRef(schema_name="s s", name="t]"), TableKind.TABLE, 10, 5
    )
    assert "[s s].[t]]]" in query and params == [5]
    big, params = sample_rows_sql(
        TableRef(schema_name="d", name="t"), TableKind.TABLE, 10**6, 5
    )
    assert "NEWID()" in big and params == [5, 100]


def test_scope_filters_schemas_and_tables():
    clause, params = table_filter([], [TableRef(schema_name="dbo", name="a")])
    assert "NOT IN" in clause and params[-2:] == ["dbo", "a"]
    clause, params = table_filter(["sales"], None)
    assert clause == "s.name IN (%s)" and params == ["sales"]


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        (
            {"type_name": "nvarchar", "max_length": 100, "precision": 0, "scale": 0},
            "nvarchar(50)",
        ),
        (
            {"type_name": "varchar", "max_length": -1, "precision": 0, "scale": 0},
            "varchar(max)",
        ),
        (
            {"type_name": "decimal", "max_length": 9, "precision": 10, "scale": 2},
            "decimal(10,2)",
        ),
        (
            {"type_name": "datetime2", "max_length": 8, "precision": 27, "scale": 7},
            "datetime2(7)",
        ),
        ({"type_name": "int", "max_length": 4, "precision": 10, "scale": 0}, "int"),
        ({"type_name": "Phone", "max_length": 20, "precision": 0, "scale": 0}, "Phone"),
    ],
)
def test_column_types(row, expected):
    assert column_type(row) == expected


def test_server_messages_are_shown_once_and_whole():
    login = pytds.OperationalError(
        'Cannot open database "x" requested by the login. The login failed. '
        "Login failed for user 'u'."
    )
    assert server_text(login).startswith('Cannot open database "x"')
    twice = pytds.OperationalError("Divide by zero. Divide by zero.")
    assert server_text(twice) == "Divide by zero."


def test_a_named_instance_that_is_not_found_does_not_stop_the_dialect(monkeypatch):
    def not_found(**_):
        raise OSError("no answer")

    monkeypatch.setattr(connection, "resolve_instance_port", not_found)
    source = SqlServerDataSource("sqlserver://u:p@h/db?instance=SHOP")
    assert source.dialect == "SQL Server"
    with pytest.raises(QueryExecutionError, match="port of instance 'SHOP'"):
        source.execute("SELECT 1")


def test_a_query_after_closing_is_explained():
    source = SqlServerDataSource("sqlserver://u:p@127.0.0.1:1/db")
    source.close()
    with pytest.raises(QueryExecutionError, match="connection was closed"):
        source.execute("SELECT 1")
