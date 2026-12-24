import httpx
import openai
import pytest

from datalyst.services.configuration.connection_check import explain_provider_error

REQUEST = httpx.Request("POST", "http://ai.test/v1")


def refused(kind, status):
    return kind("no", response=httpx.Response(status, request=REQUEST), body=None)


@pytest.mark.parametrize(
    ("error", "told"),
    [
        (openai.APIConnectionError(request=REQUEST), "server address"),
        (openai.APITimeoutError(request=REQUEST), "in time"),
        (httpx.ConnectError("refused"), "server address"),
        (refused(openai.AuthenticationError, 401), "API key"),
        (refused(openai.NotFoundError, 404), "/v1"),
        (refused(openai.RateLimitError, 429), "usage limit"),
        (ValueError("odd reply"), "refused the call: Odd reply"),
    ],
)
def test_a_failed_test_says_what_to_check(error, told):
    assert told.lower() in explain_provider_error(error).lower()
