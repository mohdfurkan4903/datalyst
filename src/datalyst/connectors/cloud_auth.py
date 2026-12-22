"""Short-lived cloud tokens used as database passwords.

Instead of storing a password, Datalyst asks the cloud for a token each time
it opens a connection, as the machine it runs on:

- **AWS RDS and Aurora (IAM authentication):** a token signed with the AWS
  credentials found the usual way (instance or task role, environment,
  ``~/.aws``). Valid for 15 minutes. Needs ``datalyst[aws]``.
- **Azure Database for PostgreSQL / MySQL (Microsoft Entra ID):** a token for
  the managed identity or other credential ``DefaultAzureCredential`` finds.
  Needs ``datalyst[azure]``.
- **Azure SQL Database and Managed Instance (Microsoft Entra ID):** the same
  credential, with Azure SQL's own token scope (``sql_server_token_source``).
- **Google Cloud SQL (IAM database authentication):** an OAuth token for the
  service account found by Application Default Credentials. Needs
  ``datalyst[gcp]``.

The database user named in the address must be set up for that sign-in on
the database side (for example ``GRANT rds_iam TO datalyst``).
"""

import re
import threading
import time
from collections.abc import Callable
from datetime import UTC

from datalyst.connectors.connection import CloudAuth, CloudProvider
from datalyst.core.exceptions import ConfigurationError, QueryExecutionError

AZURE_SCOPE = "https://ossrdbms-aad.database.windows.net/.default"
AZURE_SQL_SCOPE = "https://database.windows.net/.default"
GCP_SCOPE = "https://www.googleapis.com/auth/sqlservice.login"
RDS_HOST = re.compile(r"\.([a-z]{2}(?:-[a-z]+)+-\d)\.rds\.amazonaws\.com(?:\.cn)?$")
# Tokens are fetched again this long before they expire.
REFRESH_MARGIN_SECONDS = 300

TokenSource = Callable[[], str]


def token_source(auth: CloudAuth, host: str, port: int, user: str) -> TokenSource:
    """A function returning a current token for this database and user."""
    if not user:
        raise ConfigurationError(
            "Cloud sign-in needs the database user name in the address."
        )
    if auth.provider == CloudProvider.AWS:
        return _aws(auth, host, port, user)
    if auth.provider == CloudProvider.AZURE:
        return _cached(_azure())
    return _cached(_gcp())


def sql_server_token_source(auth: CloudAuth) -> TokenSource:
    """A token for Azure SQL Database or Managed Instance. The token names the
    identity, so no user name is needed. RDS for SQL Server and Cloud SQL for
    SQL Server have no token sign-in: they use SQL or Windows logins."""
    if auth.provider != CloudProvider.AZURE:
        cloud = "AWS RDS" if auth.provider == CloudProvider.AWS else "Google Cloud SQL"
        raise ConfigurationError(
            f"{cloud} for SQL Server has no IAM token sign-in. Use a SQL Server "
            "login and password; token sign-in works with Azure SQL (Microsoft "
            "Entra ID)."
        )
    return _cached(_azure(AZURE_SQL_SCOPE))


def aws_region(host: str) -> str | None:
    match = RDS_HOST.search(host.lower())
    return match.group(1) if match else None


def _missing(extra: str, package: str) -> ConfigurationError:
    return ConfigurationError(
        f"Cloud sign-in with {extra.upper()} needs the {package} package: install "
        f"datalyst[{extra}] (the Docker image includes it)."
    )


def _aws(auth: CloudAuth, host: str, port: int, user: str) -> TokenSource:
    try:
        import boto3
        from botocore.exceptions import BotoCoreError, ClientError
    except ImportError as e:
        raise _missing("aws", "boto3") from e
    region = auth.region or aws_region(host)
    if not region:
        raise ConfigurationError(
            f"Could not tell the AWS region from '{host}': enter it with the cloud "
            "sign-in settings."
        )
    client = boto3.client("rds", region_name=region)

    def token() -> str:
        # Signed locally with the current credentials: no network call.
        try:
            return client.generate_db_auth_token(
                DBHostname=host, Port=port, DBUsername=user, Region=region
            )
        except (BotoCoreError, ClientError) as e:
            raise QueryExecutionError(
                f"Could not get an AWS IAM token: {e}. Check that this server has "
                "AWS credentials (an instance or task role, or environment variables)."
            ) from e

    return token


def _azure(scope: str = AZURE_SCOPE) -> Callable[[], tuple[str, float]]:
    try:
        from azure.core.exceptions import ClientAuthenticationError
        from azure.identity import CredentialUnavailableError, DefaultAzureCredential
    except ImportError as e:
        raise _missing("azure", "azure-identity") from e
    credential = DefaultAzureCredential()

    def fetch() -> tuple[str, float]:
        try:
            token = credential.get_token(scope)
        except (ClientAuthenticationError, CredentialUnavailableError) as e:
            raise QueryExecutionError(
                "Could not get a Microsoft Entra ID token: "
                f"{' '.join(str(e).split())[:300]} Check that this server has a "
                "managed identity or other Azure credentials."
            ) from e
        return token.token, float(token.expires_on)

    return fetch


def _gcp() -> Callable[[], tuple[str, float]]:
    try:
        import google.auth
        from google.auth.exceptions import GoogleAuthError
        from google.auth.transport.requests import Request
    except ImportError as e:
        raise _missing("gcp", "google-auth") from e
    lock = threading.Lock()
    state: dict = {}

    def fetch() -> tuple[str, float]:
        with lock:
            try:
                if "credentials" not in state:
                    state["credentials"], _ = google.auth.default(scopes=[GCP_SCOPE])
                credentials = state["credentials"]
                credentials.refresh(Request())
            except GoogleAuthError as e:
                raise QueryExecutionError(
                    f"Could not get a Google Cloud token: {e}. Check that this "
                    "server has Application Default Credentials (a service account)."
                ) from e
            # google-auth gives a naive UTC time.
            expiry = (
                credentials.expiry.replace(tzinfo=UTC).timestamp()
                if credentials.expiry
                else 0
            )
            return credentials.token, expiry

    return fetch


def _cached(fetch: Callable[[], tuple[str, float]]) -> TokenSource:
    """Reuse a token until shortly before it expires."""
    lock = threading.Lock()
    current: list = [None, 0.0]

    def token() -> str:
        with lock:
            if current[0] is None or time.time() > current[1] - REFRESH_MARGIN_SECONDS:
                current[0], current[1] = fetch()
            return current[0]

    return token
