import json
import time
from typing import NamedTuple

import httpx
import jwt

from datalyst.connectors.sheets.answers import GOOGLE_IS_BUSY, UNEXPECTED_ANSWER
from datalyst.core.exceptions import ConfigurationError

SCOPE = "https://www.googleapis.com/auth/drive.readonly"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SIGNATURE_ALGORITHM = "RS256"
TOKEN_SECONDS = 3600


class ServiceAccount(NamedTuple):
    email: str
    private_key: str


def read_service_account(key: str) -> ServiceAccount:
    """What is needed of the JSON file Google makes for a service account."""
    try:
        content = json.loads(key)
        if content["type"] != "service_account":
            raise KeyError("type")
        account = ServiceAccount(
            email=str(content["client_email"]), private_key=str(content["private_key"])
        )
        _sign({}, account)
    except Exception as e:  # the key is parsed by several libraries
        raise ConfigurationError(
            "This is not the key of a Google service account. In the Google Cloud "
            "console, open the service account, choose Keys, Add key, JSON, and use "
            "the file it downloads."
        ) from e
    return account


def service_account_email(key: str) -> str:
    return read_service_account(key).email


class SignIn:
    """Gets a token for the account when it is first needed, and keeps it."""

    def __init__(self, account: ServiceAccount, http: httpx.Client) -> None:
        self._account = account
        self._http = http
        self._token: str | None = None

    def token(self) -> str:
        if not self._token:
            self._token = self._request_token()
        return self._token

    def _request_token(self) -> str:
        now = int(time.time())
        claims = {
            "iss": self._account.email,
            "scope": SCOPE,
            "aud": TOKEN_URL,
            "iat": now,
            "exp": now + TOKEN_SECONDS,
        }
        answer = self._http.post(
            TOKEN_URL,
            data={
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion": _sign(claims, self._account),
            },
        )
        if answer.status_code >= 500:
            raise ConfigurationError(GOOGLE_IS_BUSY)
        if answer.status_code != 200:
            raise ConfigurationError(
                f"Google does not accept the key of {self._account.email}. It may "
                "have been deleted or turned off, or this server's clock is wrong. "
                "Make a new key and add it here."
            )
        try:
            return str(answer.json()["access_token"])
        except (ValueError, KeyError, TypeError) as e:
            raise ConfigurationError(UNEXPECTED_ANSWER) from e


def _sign(claims: dict, account: ServiceAccount) -> str:
    return jwt.encode(claims, account.private_key, algorithm=SIGNATURE_ALGORITHM)
