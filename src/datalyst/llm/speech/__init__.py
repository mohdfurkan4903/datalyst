"""Turns a spoken question into text with an OpenAI-compatible service."""

from datalyst.llm.speech.recording import MAX_AUDIO_BYTES
from datalyst.llm.speech.service import (
    DEFAULT_MODELS,
    SpeechService,
    speech_service,
    voice_ready,
)
from datalyst.llm.speech.transcription import check_speech, transcribe

__all__ = [
    "DEFAULT_MODELS",
    "MAX_AUDIO_BYTES",
    "SpeechService",
    "check_speech",
    "speech_service",
    "transcribe",
    "voice_ready",
]
