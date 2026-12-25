from unittest.mock import Mock

import oracledb
import pytest

from datalyst.connectors.oracle import OracleDataSource, OracleQueryValidator
from datalyst.connectors.oracle.address import Address
from datalyst.connectors.oracle.errors import explain_error
from datalyst.connectors.oracle.introspection import column_type
from datalyst.connectors.oracle.names import schema_name
from datalyst.connectors.oracle.profiling import sample_rows_sql
from datalyst.connectors.oracle.query_runner import Answer
from datalyst.connectors.oracle.samples import OracleSamples
from datalyst.connectors.oracle.versions import product_name
from datalyst.core.connection import ConnectionSettings, TlsSettings
from datalyst.core.exceptions import (
    ConfigurationError,
    QueryExecutionError,
    UnsafeQueryError,
)
from datalyst.core.models import TableRef
from datalyst.core.rows import Taken
from datalyst.enrichment.profiler import type_family
from tests.certs import make_ca

URL = "oracle://ro:pw@db.example.com/SALES"


def test_reads_the_address():
    address = Address.parse("oracle://app%40x:p%2Fw@db:1522/sales.example.com")
    assert (address.host, address.port) == ("db", 1522)
    assert (address.user, address.password) == ("app@x", "p/w")
    assert (address.service, address.sid) == ("sales.example.com", None)
    assert address.tls_mode is None


@pytest.mark.parametrize(
    ("options", "port", "service", "sid", "mode"),
    [
        ("/SALES", 1521, "SALES", None, None),
        ("/?service_name=SALES", 1521, "SALES", None, None),
        ("/?sid=ORCL", 1521, None, "ORCL", None),
        ("/SALES?protocol=tcps", 2484, "SALES", None, "verify-full"),
        ("/SALES?sslmode=require", 2484, "SALES", None, "require"),
        ("/SALES?sslmode=disable", 1521, "SALES", None, "disable"),
    ],
)
def test_reads_the_options(options, port, service, sid, mode):
    address = Address.parse(f"oracle://ro:pw@db{options}")
    assert (address.port, address.service, address.sid) == (port, service, sid)
    assert address.tls_mode == mode


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("oracle://ro:pw@db", "service name"),
        ("oracle://db/SALES", "user"),
        ("oracle://ro:pw@db/SALES?sslmode=maybe", "Unknown sslmode"),
        ("oracle://ro:pw@db/SALES?sslmode=prefer", "another port"),
    ],
)
def test_refuses_an_unusable_address(url, message):
    with pytest.raises(ConfigurationError, match=message):
        OracleDataSource(url)


def test_cloud_sign_in_is_refused():
    connection = ConnectionSettings(url=URL, cloud_auth={"provider": "aws"})
    with pytest.raises(ConfigurationError, match="not supported for Oracle"):
        OracleDataSource(connection)


def test_a_certificate_and_key_must_belong_together():
    one, other = make_ca(), make_ca()
    tls = TlsSettings(client_cert=one.client.cert, client_key=other.client.key)
    with pytest.raises(ConfigurationError, match="belong together"):
        OracleDataSource(ConnectionSettings(url=URL, tls=tls))


def test_unqualified_names_mean_the_only_schema_or_the_users_own():
    assert OracleDataSource(URL).default_schema == "RO"
    assert OracleDataSource(URL, include_schemas=["sales"]).default_schema == "SALES"
    assert OracleDataSource(URL, include_schemas=["a", "b"]).default_schema == "RO"
    assert schema_name("Sales Ops") == "Sales Ops"


@pytest.mark.parametrize(
    ("version", "name"),
    [
        ("12.1.0.2.0", "12c"),
        ("19.3.0.0.0", "19c"),
        ("21.3.0.0.0", "21c"),
        ("23.8.0.25.4", "23ai"),
        ("23.26.4.0.0", "26ai"),
        ("99.1", ""),
        ("", ""),
    ],
)
def test_the_product_name(version, name):
    assert product_name(version) == name


def _type(name, precision=None, scale=None, chars=0):
    return column_type(
        {
            "data_type": name,
            "data_precision": precision,
            "data_scale": scale,
            "char_length": chars,
            "data_length": 16,
        }
    )


def test_types_are_written_as_in_create_table():
    assert _type("VARCHAR2", chars=50) == "varchar2(50)"
    assert _type("NUMBER") == "number"
    assert _type("NUMBER", None, 0) == "integer"
    assert _type("NUMBER", 10, 0) == "number(10)"
    assert _type("NUMBER", 10, 2) == "number(10,2)"
    assert _type("RAW") == "raw(16)"
    assert _type("TIMESTAMP(6) WITH TIME ZONE") == "timestamp(6) with time zone"


@pytest.mark.parametrize(
    ("data_type", "family"),
    [
        ("varchar2(50)", "text"),
        ("nvarchar2(50)", "text"),
        ("nvarchar(50)", "text"),
        ("clob", "text"),
        ("number", "integer"),
        ("number(10)", "integer"),
        ("number(10,2)", "decimal"),
        ("binary_double", "decimal"),
        ("binary(16)", "other"),
        ("raw(16)", "other"),
        ("timestamp(6)", "temporal"),
    ],
)
def test_oracle_types_are_profiled_by_family(data_type, family):
    assert type_family(data_type) == family


def test_only_big_tables_are_sampled_by_block():
    table = TableRef(schema_name="S", name="T")
    assert "SAMPLE" not in sample_rows_sql(table, None, 100)
    assert "SAMPLE" not in sample_rows_sql(table, 50_000, 100)
    assert "SAMPLE BLOCK (0.200000)" in sample_rows_sql(table, 1_000_000, 100)
    assert "SAMPLE BLOCK (0.000001)" in sample_rows_sql(table, 10**15, 100)


def test_a_small_table_is_read_once_whatever_its_name():
    reader = Mock()
    reader.fetch.return_value = [{"table_type": "TABLE", "row_estimate": 5}]
    reader.read.return_value = Answer([], Taken([[1]]))
    table = TableRef(schema_name="S", name="SAMPLES")
    assert OracleSamples(Mock(), reader).sample_rows(table, 10).row_count == 1
    assert reader.read.call_count == 1


ALLOWED = [
    "SELECT * FROM shop.orders FETCH FIRST 5 ROWS ONLY",
    "WITH a AS (SELECT 1 x FROM dual) SELECT x FROM a",
    "SELECT LISTAGG(name, ', ') WITHIN GROUP (ORDER BY name) FROM shop.products",
    "SELECT MAX(a) KEEP (DENSE_RANK LAST ORDER BY b) FROM t",
    "SELECT id FROM t START WITH id = 1 CONNECT BY PRIOR id = parent",
    "SELECT * FROM (SELECT a, b FROM t) PIVOT (SUM(a) FOR b IN ('x' AS x))",
    "SELECT DBMS_LOB.SUBSTR(notes, 100, 1), dbms_lob.getlength(notes) FROM t",
    "SELECT TO_CHAR(d, 'YYYY-MM'), NVL(x, 0), DECODE(a, 1, 'x') FROM t",
    "SELECT 1 FROM a MINUS SELECT 2 FROM b",
    "SELECT email FROM t WHERE email = 'a@b.com'",
]
REFUSED = [
    "DELETE FROM t",
    "UPDATE t SET a = 1",
    "DROP TABLE t",
    "BEGIN DELETE FROM t; END;",
    "SELECT 1 FROM dual; DROP TABLE t",
    "SELECT * FROM t FOR UPDATE",
    "SELECT s.NEXTVAL FROM dual",
    "SELECT * FROM t@other",
    "SELECT f@other(1) FROM dual",
    "SELECT f(1)@other FROM dual",
    "SELECT utl_http.request('http://x') FROM dual",
    "SELECT CURSOR(SELECT 1 FROM dual) FROM dual",
    "SELECT id, cursor (SELECT * FROM b) AS c FROM a",
    "SELECT sys.utl_http.request('http://x') FROM dual",
    "SELECT \"UTL_HTTP\".request('http://x') FROM dual",
    "SELECT UTL_INADDR.get_host_address('x') FROM dual",
    "SELECT * FROM TABLE(DBMS_XPLAN.DISPLAY)",
    "SELECT * FROM TABLE(DBMS_XPLAN.DISPLAY())",
    "SELECT DBMS_LOB.FILEOPEN(a) FROM t",
    "SELECT shop.do_something(1) FROM dual",
    "SELECT HTTPURITYPE('http://x').getclob() FROM dual",
    "SELECT BFILENAME('D', 'x') FROM dual",
    "SELECT EXTRACTVALUE(XMLTYPE('<a/>'), '/a') FROM dual",
    "SELECT dbms_pipe.receive_message('a', 10) FROM dual",
    ("WITH FUNCTION f RETURN NUMBER IS BEGIN RETURN 1; END; SELECT f FROM dual"),
    "",
]


@pytest.mark.parametrize("query", ALLOWED)
def test_ordinary_queries_are_allowed(query):
    assert OracleQueryValidator().validate(query + ";") == query


@pytest.mark.parametrize("query", REFUSED)
def test_anything_else_is_refused(query):
    with pytest.raises(UnsafeQueryError):
        OracleQueryValidator().validate(query)


@pytest.mark.parametrize(
    "query", ["DROP TABLE t", "/* SELECT */ DROP TABLE t", "-- SELECT\nDELETE FROM t"]
)
def test_only_queries_are_ever_sent(query):
    # A schema change would end the read-only transaction, so it stops here
    # even when nothing checked the query first.
    with pytest.raises(QueryExecutionError, match="Only SELECT"):
        OracleDataSource(URL).execute(query)


def test_a_connection_lost_to_the_time_limit_is_reported_as_the_limit():
    error = oracledb.OperationalError(
        "DPY-4011: the database or network closed the connection\n"
        "socket timed out while recovering from previous socket timeout"
    )
    message = explain_error(error, Address.parse(URL), encrypted=False)
    assert "maximum execution time" in message
