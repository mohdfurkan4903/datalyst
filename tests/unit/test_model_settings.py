"""Settings of an AI model that can't work are refused when they are saved."""

import pytest

from datalyst.config import resolve
from datalyst.core.exceptions import ConfigurationError
from datalyst.services.configuration.model_checks import check_models


def check(entered, stored=None, environ=None):
    values = {**(stored or {}), **entered}
    kept = {k: v for k, v in values.items() if v not in (None, "")}
    check_models(resolve(kept, environ or {}).settings, entered)


@pytest.mark.parametrize(
    ("entered", "problem"),
    [
        ({"llm.provider": "opnai"}, "llm.provider: 'opnai' is not a known provider"),
        (
            {"llm.provider": "groq", "llm.model": ""},
            "llm.model: enter the name of the model to use",
        ),
        ({"describe.provider": "opnai", "describe.model": "m"}, "describe.provider"),
        ({"describe.provider": "groq"}, "describe.model: enter the name of the model"),
        ({"embeddings.provider": "openai"}, "embeddings.model: enter the name"),
        (
            {"embeddings.provider": "groq", "embeddings.model": "m"},
            "'groq' has no embedding models",
        ),
        ({"voice.provider": "opnai", "voice.model": "m"}, "voice.provider"),
        ({"voice.provider": "local", "voice.model": "m"}, "voice.base_url"),
    ],
)
def test_what_can_not_work_is_refused(entered, problem):
    with pytest.raises(ConfigurationError) as caught:
        check(entered)
    assert problem in str(caught.value)


def test_the_message_says_which_providers_there_are():
    with pytest.raises(ConfigurationError, match="Use one of: .*openai.*groq|groq"):
        check({"llm.provider": "opnai"})


@pytest.mark.parametrize(
    "entered",
    [
        {"llm.provider": "groq", "llm.model": "m"},
        {"llm.provider": "vllm", "llm.model": "m", "llm.base_url": "http://ai:8000/v1"},
        {"llm.provider": "ollama", "llm.model": "m"},
        # Not offered on the page, but LangChain has it: people run their own.
        {"llm.provider": "azure_openai", "llm.model": "m"},
        {"llm.provider": "openai", "llm.model": ""},  # back to the default
        {"embeddings.provider": "", "embeddings.model": ""},  # off
        {"describe.provider": ""},  # the main model
        {"voice.provider": "openai"},  # has a model of its own
        {"voice.provider": "mine", "voice.model": "m", "voice.base_url": "http://ai"},
        {"sync.batch_size": 5},
    ],
)
def test_what_may_work_is_saved(entered):
    check(entered)


def test_what_was_set_elsewhere_stops_no_other_change():
    broken = {"DATALYST__LLM__PROVIDER": "opnai"}
    check({"sync.batch_size": 5}, environ=broken)
    check({"llm.model": "m"}, environ=broken)
    check({"sync.batch_size": 5}, stored={"embeddings.provider": "groq"})
