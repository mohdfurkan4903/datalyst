"""Cloud tokens. AWS tokens are signed locally, so they are tested for real with
made-up credentials; Azure and Google need their clouds, so their SDKs are
replaced with fakes and only Datalyst's side (scope, caching, errors) is tested.
"""

import datetime
import sys
import types
from urllib.parse import parse_qs, urlsplit

import pytest

from datalyst.connectors import cloud_auth
from datalyst.connectors.cloud_auth import (
    AZURE_SCOPE,
    GCP_SCOPE,
    aws_region,
    token_source,
)
from datalyst.connectors.connection import CloudAuth
from datalyst.core.exceptions import ConfigurationError, QueryExecutionError


@pytest.mark.parametrize(
    ("host", "region"),
    [
        ("mydb.abc123.eu-west-1.rds.amazonaws.com", "eu-west-1"),
        ("cluster.cluster-ro-xyz.us-gov-west-1.rds.amazonaws.com", "us-gov-west-1"),
        ("mydb.abc.cn-north-1.rds.amazonaws.com.cn", "cn-north-1"),
        ("db.internal", None),
    ],
)
def test_aws_region_from_the_host(host, region):
    assert aws_region(host) == region


def test_aws_token_is_a_signed_rds_request(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIDEXAMPLE")
    monkeypatch.setenv(
        "AWS_SECRET_ACCESS_KEY", "wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY"
    )
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    host = "mydb.abc123.eu-west-1.rds.amazonaws.com"
    token = token_source(CloudAuth(provider="aws"), host, 5432, "datalyst")()
    parts = urlsplit("https://" + token)
    query = parse_qs(parts.query)
    assert parts.hostname == host and parts.port == 5432
    assert query["Action"] == ["connect"] and query["DBUser"] == ["datalyst"]
    assert "eu-west-1/rds-db" in query["X-Amz-Credential"][0]
    assert query["X-Amz-Expires"] == ["900"]


def test_aws_needs_a_region_for_other_hosts():
    with pytest.raises(ConfigurationError, match="AWS region"):
        token_source(CloudAuth(provider="aws"), "db.internal", 5432, "u")


def test_aws_region_can_be_given(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIDEXAMPLE")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "secret")
    token = token_source(
        CloudAuth(provider="aws", region="ap-south-1"), "db.internal", 3306, "u"
    )()
    assert "ap-south-1" in token


def test_cloud_sign_in_needs_a_user():
    with pytest.raises(ConfigurationError, match="user name"):
        token_source(CloudAuth(provider="azure"), "h", 5432, "")


def _fake_azure(monkeypatch, fail: bool = False):
    calls = []

    class Unavailable(Exception):
        pass

    class Credential:
        def get_token(self, scope):
            calls.append(scope)
            if fail:
                raise Unavailable("no managed identity endpoint")
            expires = datetime.datetime.now().timestamp() + 3600
            return types.SimpleNamespace(
                token=f"entra-{len(calls)}", expires_on=expires
            )

    identity = types.ModuleType("azure.identity")
    identity.DefaultAzureCredential = Credential
    identity.CredentialUnavailableError = Unavailable
    core = types.ModuleType("azure.core.exceptions")
    core.ClientAuthenticationError = type("ClientAuthenticationError", (Exception,), {})
    monkeypatch.setitem(sys.modules, "azure.identity", identity)
    monkeypatch.setitem(sys.modules, "azure.core.exceptions", core)
    return calls


def test_azure_token_is_cached_until_near_expiry(monkeypatch):
    calls = _fake_azure(monkeypatch)
    token = token_source(
        CloudAuth(provider="azure"), "srv.postgres.database.azure.com", 5432, "me@corp"
    )
    assert token() == "entra-1"
    assert token() == "entra-1"
    assert calls == [AZURE_SCOPE]
    monkeypatch.setattr(cloud_auth.time, "time", lambda: 10**12)
    assert token() == "entra-2"


def test_azure_failure_is_explained(monkeypatch):
    _fake_azure(monkeypatch, fail=True)
    token = token_source(CloudAuth(provider="azure"), "h", 5432, "me")
    with pytest.raises(QueryExecutionError, match="managed identity"):
        token()


def test_gcp_token_uses_the_cloud_sql_scope(monkeypatch):
    seen = {}

    class Credentials:
        token = None
        expiry = None

        def refresh(self, request):
            self.token = "ya29.token"
            # google-auth keeps a naive UTC time.
            self.expiry = datetime.datetime.now(datetime.UTC).replace(
                tzinfo=None
            ) + datetime.timedelta(hours=1)

    import google.auth

    def default(scopes):
        seen["scopes"] = scopes
        return Credentials(), "project"

    monkeypatch.setattr(google.auth, "default", default)
    token = token_source(CloudAuth(provider="gcp"), "10.0.0.3", 5432, "sa@p.iam")
    assert token() == "ya29.token"
    assert seen["scopes"] == [GCP_SCOPE]


def test_missing_package_says_which_extra_to_install(monkeypatch):
    monkeypatch.setitem(sys.modules, "boto3", None)
    with pytest.raises(ConfigurationError, match=r"datalyst\[aws\]"):
        token_source(
            CloudAuth(provider="aws"), "x.eu-west-1.rds.amazonaws.com", 5432, "u"
        )
