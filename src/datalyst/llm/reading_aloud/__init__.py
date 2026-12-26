"""Reads an answer aloud with a voice that runs beside Datalyst (Pocket TTS)."""

from datalyst.llm.reading_aloud.voice import (
    LONGEST_TEXT,
    can_read_aloud,
    check_voice,
    read_aloud,
)

__all__ = ["LONGEST_TEXT", "can_read_aloud", "check_voice", "read_aloud"]
