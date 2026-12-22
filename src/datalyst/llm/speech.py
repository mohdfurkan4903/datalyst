"""Turns a spoken question into text with an OpenAI-compatible service."""

import io
import os
import sys
import wave
from array import array
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from datalyst.config import Settings
from datalyst.core.exceptions import (
    ConfigurationError,
    LLMError,
    LLMRateLimitedError,
    brief,
)

DEFAULT_MODELS = {"openai": "gpt-transcribe", "groq": "whisper-large-v3-turbo"}
BASE_URLS = {"groq": "https://api.groq.com/openai/v1"}
KEY_ENV_VARS = {"openai": "OPENAI_API_KEY"}
MAX_AUDIO_BYTES = 10 * 1024 * 1024
MAX_SECONDS = 300
MIN_SECONDS = 0.3
# A recording that never gets louder than this share of full scale holds no
# speech. Speech models make up words for silence, so it isn't sent.
QUIET = 0.01
# Whisper reads about 224 tokens of hint.
HINT_CHARS = 600
AUDIO_TYPES = ("wav", "mp3", "m4a", "mp4", "webm", "ogg", "flac")
NOTHING_HEARD = "I didn't hear anything. Check the microphone and try again."


@dataclass(frozen=True)
class SpeechService:
    provider: str
    model: str
    api_key: str | None
    base_url: str | None


def speech_service(settings: Settings) -> SpeechService | None:
    """The configured service, or None when voice is off or has no provider."""
    if not settings.voice_enabled:
        return None
    llm = settings.llm_provider.strip().lower()
    provider = settings.voice_provider or (llm if llm in DEFAULT_MODELS else None)
    if provider is None:
        return None
    key = settings.voice_api_key
    base_url = settings.voice_base_url
    if provider == llm:
        key = key or settings.llm_api_key
        # A company proxy in front of the provider serves both.
        base_url = base_url or settings.llm_base_url
    model = settings.voice_model or DEFAULT_MODELS.get(provider)
    base_url = base_url or BASE_URLS.get(provider)
    secret = (
        key.get_secret_value() if key else os.getenv(KEY_ENV_VARS.get(provider, ""))
    )
    if model is None or (provider == "local" and not base_url):
        return None
    if provider != "local" and not secret:
        return None
    return SpeechService(provider, model, secret, base_url)


def voice_ready(settings: Settings) -> bool:
    return speech_service(settings) is not None


def transcribe(
    settings: Settings, audio: bytes, filename: str, names: Sequence[str] = ()
) -> str:
    """What was said. ``names`` are words likely to be used, such as table
    names, which helps with ones a speech model wouldn't know."""
    service = speech_service(settings)
    if service is None:
        raise ConfigurationError(
            "Voice is not set up. An admin can choose a speech-to-text provider on "
            "the Settings page, under Advanced."
        )
    kind = filename.rpartition(".")[2].lower()
    if kind not in AUDIO_TYPES:
        raise ConfigurationError(f"Send audio as one of: {', '.join(AUDIO_TYPES)}.")
    if len(audio) > MAX_AUDIO_BYTES:
        raise ConfigurationError("That recording is too long. Keep it under 5 minutes.")
    if not audio or (kind == "wav" and _is_silent(audio)):
        raise ConfigurationError(NOTHING_HEARD)

    import openai

    client = openai.OpenAI(
        api_key=service.api_key or "none",
        base_url=service.base_url,
        timeout=settings.llm_timeout_seconds,
        max_retries=settings.llm_max_retries,
    )
    options: dict[str, Any] = {}
    if hint := _hint(names):
        options["prompt"] = hint
    if language := settings.voice_language:
        if service.model.startswith("gpt-transcribe"):
            options["extra_body"] = {"languages": [language]}
        else:
            options["language"] = language
    try:
        with client:
            reply = client.audio.transcriptions.create(
                model=service.model, file=(f"question.{kind}", audio), **options
            )
    except openai.RateLimitError as e:
        raise LLMRateLimitedError(
            f"The speech-to-text limit was reached: {brief(e)}"
        ) from e
    except openai.OpenAIError as e:
        raise LLMError(f"Could not turn the recording into text: {brief(e)}") from e
    text = " ".join(str(getattr(reply, "text", reply)).split())
    if not any(character.isalnum() for character in text):
        raise ConfigurationError(NOTHING_HEARD)
    return text


def check_speech(settings: Settings) -> str:
    """Send a second of humming: that it is answered shows the service works."""
    samples = array("h", (8000 if i // 40 % 2 else -8000 for i in range(16_000)))
    if sys.byteorder == "big":
        samples.byteswap()
    recording = io.BytesIO()
    with wave.open(recording, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(16_000)
        file.writeframes(samples.tobytes())
    try:
        transcribe(settings, recording.getvalue(), "test.wav")
    except ConfigurationError as e:
        if str(e) != NOTHING_HEARD:
            raise
    service = speech_service(settings)
    return f"{service.model} answered" if service else ""


def _hint(names: Sequence[str]) -> str:
    hint = ""
    for name in names:
        words = name.replace("_", " ").replace(".", " ")
        if len(hint) + len(words) > HINT_CHARS:
            break
        hint += f", {words}" if hint else words
    return hint


def _is_silent(audio: bytes) -> bool:
    """Whether a WAV holds no speech; also refuses broken or too long ones."""
    try:
        with wave.open(io.BytesIO(audio)) as file:
            width, rate = file.getsampwidth(), file.getframerate()
            frames = file.readframes(file.getnframes())
            seconds = len(frames) / (width * file.getnchannels() * rate)
    except (wave.Error, EOFError, ZeroDivisionError) as e:
        raise ConfigurationError("That recording could not be read.") from e
    if seconds > MAX_SECONDS:
        raise ConfigurationError("That recording is too long. Keep it under 5 minutes.")
    if seconds < MIN_SECONDS:
        return True
    if width != 2:
        return False  # can't tell: let the service decide
    samples = array("h", frames[: len(frames) // 2 * 2])
    if sys.byteorder == "big":
        samples.byteswap()
    return max(map(abs, samples)) < QUIET * 2**15
