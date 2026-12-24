"""Refuses settings of an AI model that can't work."""

from collections.abc import Mapping
from typing import Any

from datalyst.config import Settings, option
from datalyst.core.exceptions import ConfigurationError
from datalyst.llm.speech import DEFAULT_MODELS as DEFAULT_SPEECH_MODELS

MODEL_SECTIONS = ("llm", "describe", "embeddings", "voice")


def check_models(settings: Settings, entered: Mapping[str, Any]) -> None:
    """Refuse a provider or a model that can't work. Only what was ``entered`` is
    looked at, so what the environment sets, or was saved before, stops no one from
    changing something else."""
    problems = [
        problem
        for section in MODEL_SECTIONS
        for problem in _find_problems(section, settings, entered)
    ]
    if problems:
        raise ConfigurationError(f"Invalid settings: {'; '.join(problems)}")


def _find_problems(
    section: str, settings: Settings, entered: Mapping[str, Any]
) -> list[str]:
    provider = getattr(settings, f"{section}_provider")
    names = {f"{section}.{key}" for key in ("provider", "model", "base_url")}
    if names.isdisjoint(entered) or not provider:
        return []  # without a provider it is off, or uses the main model's
    provider_name = f"{section}.provider"
    if provider_name in entered and (problem := _provider_problem(section, settings)):
        return [f"{provider_name}: {problem}"]
    problems = []
    if _needs_model(section, settings) and not _has_model(section, settings, entered):
        problems.append(f"{section}.model: enter the name of the model to use")
    if provider == "local" and not getattr(settings, f"{section}_base_url"):
        problems.append(f"{section}.base_url: enter the address of your server")
    return problems


def _needs_model(section: str, settings: Settings) -> bool:
    """Whether the provider is one that we know no default model for."""
    if section == "llm":
        return settings.llm_provider != Settings().llm_provider
    if section == "describe":
        return settings.describe_provider != settings.llm_provider
    if section == "voice":
        return settings.voice_provider not in DEFAULT_SPEECH_MODELS
    return True


def _has_model(section: str, settings: Settings, entered: Mapping[str, Any]) -> bool:
    model = getattr(settings, f"{section}_model")
    if section == "llm":
        # Left empty, it is the default: a model of the default provider.
        return bool(model and str(entered.get("llm.model", model) or "").strip())
    return bool(model)


def _provider_problem(section: str, settings: Settings) -> str | None:
    """Why the section's provider can't be used, or None. Besides the ones offered,
    any that LangChain knows and is installed for can be: people run their own."""
    from datalyst.llm.factory import chat_provider_problem, embeddings_provider_problem

    provider = getattr(settings, f"{section}_provider")
    offered = option(f"{section}.provider").choices
    if provider in offered:
        return None
    if section == "voice":
        # With an address, anything that speaks OpenAI's language works.
        problem = None if settings.voice_base_url else "is not a known provider"
    elif section == "embeddings":
        problem = embeddings_provider_problem(provider)
    else:
        problem = chat_provider_problem(provider)
    if not problem:
        return None
    return f"'{provider}' {problem}. Use one of: {', '.join(offered)}"
