import pytest

from datalyst.config import Settings
from datalyst.connectors import create_datasource, datasource_kind, supported_schemes
from datalyst.core.exceptions import UnsupportedDataSourceError


def test_postgres_is_registered():
    assert {"postgres", "postgresql"} <= set(supported_schemes())


@pytest.mark.parametrize(
    ("url", "kind"),
    [
        ("postgresql://u@h/db", "postgresql"),
        ("postgres://u@h/db", "postgresql"),
        ("sqlserver://u@h/db", "sqlserver"),
        ("mssql://u@h/db", "sqlserver"),
        ("oracle://u@h/db", "oracle"),
        ("clickhouse://u@h/db", "clickhouse"),
        ("clickhousedb://u@h/db", "clickhouse"),
        ("mongodb://u@h/db", "mongodb"),
        ("mongodb+srv://u@h/db", "mongodb"),
        ("postgresql+psycopg://u@h/db", "postgresql"),
    ],
)
def test_datasource_kind(url, kind):
    assert datasource_kind(url) == kind


def test_unknown_scheme_is_rejected():
    settings = Settings()
    with pytest.raises(UnsupportedDataSourceError, match="redis"):
        create_datasource("redis://localhost/db", settings)
