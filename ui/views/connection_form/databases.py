"""What each kind of database needs in the form. A new kind is a new entry."""

from dataclasses import dataclass, field

ANY_CLOUD = {
    "password": "User name and password",
    "aws": "AWS IAM (RDS and Aurora)",
    "azure": "Microsoft Entra ID (Azure Database)",
    "gcp": "Google Cloud IAM (Cloud SQL)",
}
PASSWORD_ONLY = {"password": "User name and password"}
TLS_MODES = {
    "": "Default (encrypt when the server offers it)",
    "disable": "Off: never encrypt",
    "prefer": "Prefer: encrypt when the server offers it",
    "require": "Require: always encrypt, don't check the certificate",
    "verify-ca": "Verify CA: encrypt and check the certificate is trusted",
    "verify-full": "Verify full: also check it is for this host name (safest)",
}


@dataclass(frozen=True)
class Database:
    label: str
    port: int
    options_example: str
    sign_in_methods: dict[str, str] = field(default_factory=lambda: ANY_CLOUD)
    asks_aws_region: bool = True
    user_is_required: bool = True

    database_label: str = "Database name"
    missing_database: str | None = None  # what to say, where it is required

    # Options that stand in for a field, when they are among the extra ones.
    option_for_database: str | None = None
    option_for_port: str | None = None

    can_have_several_hosts: bool = False  # with mongodb+srv, or in a list

    tls_modes: dict[str, str] = field(default_factory=lambda: TLS_MODES)
    can_encrypt_if_offered: bool = True  # the "prefer" mode
    tls_port_hint: str | None = None
    takes_client_certificates: bool = True


DATABASES = {
    "postgresql": Database(
        label="PostgreSQL",
        port=5432,
        options_example="application_name=datalyst&options=-csearch_path%3Danalytics",
    ),
    "mysql": Database(
        label="MySQL or MariaDB",
        port=3306,
        options_example="charset=utf8mb4",
    ),
    "sqlserver": Database(
        label="SQL Server or Azure SQL",
        port=1433,
        options_example="instance=SQLEXPRESS (its port is then looked up)",
        option_for_port="instance=",
        # It takes tokens only on Azure SQL; RDS and Cloud SQL use logins.
        sign_in_methods={
            "password": "SQL Server login and password",
            "azure": "Microsoft Entra ID (Azure SQL)",
        },
        # It always offers TLS, so the default and prefer encrypt.
        tls_modes=TLS_MODES
        | {
            "": "Default (always encrypt, don't check the certificate)",
            "prefer": "Prefer: same as the default on SQL Server",
        },
        takes_client_certificates=False,
    ),
    "oracle": Database(
        label="Oracle",
        port=1521,
        options_example="sid=ORCL (instead of a service name)",
        sign_in_methods=PASSWORD_ONLY,
        database_label="Service name",
        missing_database="Enter the service name.",
        option_for_database="sid=",
        tls_modes=TLS_MODES | {"": "Default (not encrypted)"},
        can_encrypt_if_offered=False,
        tls_port_hint="Set the port to the encrypted (TCPS) one, usually 2484.",
    ),
    "clickhouse": Database(
        label="ClickHouse",
        port=8123,
        options_example="secure=true",
        sign_in_methods=PASSWORD_ONLY,
        tls_modes=TLS_MODES
        | {"": "Default (encrypted and checked on port 8443, otherwise not encrypted)"},
        can_encrypt_if_offered=False,
        tls_port_hint="Set the port to the encrypted (HTTPS) one, usually 8443.",
    ),
    "mongodb": Database(
        label="MongoDB",
        port=27017,
        options_example="authSource=admin (where the user is kept)&replicaSet=rs0",
        sign_in_methods={
            "password": "User name and password, or a client certificate",
            "aws": "AWS IAM (Atlas)",
        },
        asks_aws_region=False,
        user_is_required=False,  # a certificate or AWS names it
        missing_database="Enter the database name.",
        can_have_several_hosts=True,
        tls_modes=TLS_MODES
        | {
            "": "Default (encrypted and checked for mongodb+srv, otherwise not "
            "encrypted)"
        },
        can_encrypt_if_offered=False,
        tls_port_hint="The port stays the same.",
    ),
}
# A file on the server: it has no address, sign-in or encryption.
SQLITE = "sqlite"
KIND_LABELS = {kind: database.label for kind, database in DATABASES.items()} | {
    SQLITE: "SQLite file on the server"
}
# Other spellings of a kind in an address.
SAME_KIND = {
    "postgres": "postgresql",
    "mssql": "sqlserver",
    "clickhousedb": "clickhouse",
}


def database_of(kind: str) -> Database:
    """For an address that isn't complete yet: the commonest choices."""
    return DATABASES.get(kind, DATABASES["postgresql"])


def kind_of(url: str) -> str:
    scheme = url.split("://", 1)[0].split("+")[0].lower()
    return SAME_KIND.get(scheme, scheme)
