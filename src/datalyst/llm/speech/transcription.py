from collections.abc import Sequence
from typing import Any

from datalyst.config import Settings
from datalyst.core.exceptions import (
    ConfigurationError,
    LLMRateLimitedError,
    SpeechToTextError,
    brief,
)
from datalyst.llm.speech.recording import (
    NOTHING_HEARD,
    audio_type,
    one_second_of_humming,
    refuse_without_question,
)
from datalyst.llm.speech.service import SpeechService, speech_service

# Whisper reads about 224 tokens of hint.
HINT_CHARS = 600


def transcribe(
    settings: Settings, audio: bytes, filename: str, names: Sequence[str] = ()
) -> str:
    """What was said. ``names`` are words likely to be used, such as table
    names, which helps with ones a speech model wouldn't know."""
    service = speech_service(settings)
    if service is None:
        raise ConfigurationError(
            "Voice is not set up. An admin can choose a speech-to-text provider "
            "under Advanced."
        )
    type_of_audio = audio_type(filename)
    refuse_without_question(audio, type_of_audio)
    options = {
        **_hint_option(names),
        **_language_option(service.model, settings.voice_language),
    }
    reply = _send(settings, service, (f"question.{type_of_audio}", audio), options)
    words = " ".join(reply.split())
    if not any(character.isalnum() for character in words):
        raise ConfigurationError(NOTHING_HEARD)
    return words


def check_speech(settings: Settings) -> str:
    """Send a second of humming: that it is answered shows the service works."""
    try:
        transcribe(settings, one_second_of_humming(), "test.wav")
    except ConfigurationError as e:
        if str(e) != NOTHING_HEARD:
            raise
    service = speech_service(settings)
    return f"{service.model} answered" if service else ""


def _hint_option(names: Sequence[str]) -> dict[str, Any]:
    hint = _hint(names)
    return {"prompt": hint} if hint else {}


def _hint(names: Sequence[str]) -> str:
    hint = ""
    for name in names:
        words = name.replace("_", " ").replace(".", " ")
        if len(hint) + len(words) > HINT_CHARS:
            break
        hint += f", {words}" if hint else words
    return hint


def _language_option(model: str, language: str | None) -> dict[str, Any]:
    if not language:
        return {}
    if model.startswith("gpt-transcribe"):
        return {"extra_body": {"languages": [language]}}
    return {"language": language}


def _send(
    settings: Settings,
    service: SpeechService,
    file: tuple[str, bytes],
    options: dict[str, Any],
) -> str:
    import openai

    client = openai.OpenAI(
        api_key=service.api_key or "none",
        base_url=service.base_url,
        timeout=settings.llm_timeout_seconds,
        max_retries=settings.llm_max_retries,
    )
    try:
        with client:
            reply = client.audio.transcriptions.create(
                model=service.model, file=file, **options
            )
    except openai.RateLimitError as e:
        raise LLMRateLimitedError(
            f"The speech-to-text limit was reached: {brief(e)}"
        ) from e
    except openai.OpenAIError as e:
        raise SpeechToTextError(
            f"Could not turn the recording into text: {brief(e)}"
        ) from e
    return str(getattr(reply, "text", reply))
