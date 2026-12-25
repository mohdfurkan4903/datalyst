"""Which speech-to-text service the settings choose."""

import os
from dataclasses import dataclass

from datalyst.config import Settings

DEFAULT_MODELS = {"openai": "gpt-transcribe", "groq": "whisper-large-v3-turbo"}
BASE_URLS = {"groq": "https://api.groq.com/openai/v1"}
KEY_ENV_VARS = {"openai": "OPENAI_API_KEY"}
# A service of one's own: it has an address, and may need no key.
LOCAL = "local"


@dataclass(frozen=True)
class SpeechService:
    provider: str
    model: str
    api_key: str | None
    base_url: str | None


def voice_ready(settings: Settings) -> bool:
    return speech_service(settings) is not None


def speech_service(settings: Settings) -> SpeechService | None:
    """The configured service, or None when voice is off or something is missing."""
    provider = _provider(settings)
    if not settings.voice_enabled or provider is None:
        return None
    model = settings.voice_model or DEFAULT_MODELS.get(provider)
    api_key = _api_key(settings, provider)
    base_url = _base_url(settings, provider)
    can_be_reached = base_url if provider == LOCAL else api_key
    if model is None or not can_be_reached:
        return None
    return SpeechService(provider, model, api_key, base_url)


def _provider(settings: Settings) -> str | None:
    """The one chosen for voice, or else the one that answers questions."""
    if settings.voice_provider:
        return settings.voice_provider
    llm_provider = _llm_provider(settings)
    return llm_provider if llm_provider in DEFAULT_MODELS else None


def _api_key(settings: Settings, provider: str) -> str | None:
    key = settings.voice_api_key
    if provider == _llm_provider(settings):
        key = key or settings.llm_api_key
    if key:
        return key.get_secret_value()
    return os.getenv(KEY_ENV_VARS.get(provider, ""))


def _base_url(settings: Settings, provider: str) -> str | None:
    base_url = settings.voice_base_url
    if provider == _llm_provider(settings):
        # A company proxy in front of the provider serves both.
        base_url = base_url or settings.llm_base_url
    return base_url or BASE_URLS.get(provider)


def _llm_provider(settings: Settings) -> str:
    return settings.llm_provider.strip().lower()
