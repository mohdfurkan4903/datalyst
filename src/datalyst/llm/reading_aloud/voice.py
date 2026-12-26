import io
import time
import wave

import httpx

from datalyst.config import Settings
from datalyst.core.exceptions import ConfigurationError, VoiceError
from datalyst.llm.reading_aloud.spoken_text import as_spoken

LONGEST_TEXT = 1000
SECONDS_TO_CONNECT = 2.0
# After this the browser's own voice reads it, which is better than more silence.
SECONDS_TO_READ = 12.0
SAMPLE = "This is how answers sound. Sales went up by 12% to $4.2 million."


def can_read_aloud(settings: Settings) -> bool:
    return bool(settings.reading_enabled and settings.reading_url)


def read_aloud(settings: Settings, text: str, speaker: str | None = None) -> bytes:
    """The text as sound (WAV), read by the chosen speaker or by another one."""
    if not can_read_aloud(settings):
        raise ConfigurationError("The natural voice is not set up.")
    spoken = as_spoken(text)
    if not any(character.isalnum() for character in spoken):
        raise ConfigurationError("There is nothing to read.")
    return _with_its_length(_receive(settings, spoken, speaker))


def check_voice(settings: Settings) -> str:
    sound = read_aloud(settings, SAMPLE)
    with wave.open(io.BytesIO(sound)) as file:
        seconds = file.getnframes() / file.getframerate()
    speaker = settings.reading_speaker.capitalize()
    return f"{speaker} read a sentence of {seconds:.0f} seconds"


def _receive(settings: Settings, spoken: str, speaker: str | None) -> bytes:
    address = f"{(settings.reading_url or '').rstrip('/')}/tts"
    form = {"text": spoken, "voice_url": speaker or settings.reading_speaker}
    limits = httpx.Timeout(SECONDS_TO_READ, connect=SECONDS_TO_CONNECT)
    started = time.monotonic()
    sound = bytearray()
    try:
        with httpx.stream("POST", address, data=form, timeout=limits) as reply:
            reply.raise_for_status()
            for part in reply.iter_bytes():
                sound += part
                # It sends little by little, so the limits above never end it.
                if time.monotonic() - started > SECONDS_TO_READ:
                    raise VoiceError("The natural voice is too slow on this server.")
    except (httpx.HTTPError, httpx.InvalidURL) as e:
        raise VoiceError(
            "The natural voice did not answer. Check that its service is running."
        ) from e
    return bytes(sound)


def _with_its_length(sound: bytes) -> bytes:
    """The voice starts to send before it knows how long the sound will be, so it
    gives a wrong length, and browsers need the right one."""
    try:
        with wave.open(io.BytesIO(sound)) as file:
            channels, width = file.getnchannels(), file.getsampwidth()
            rate, samples = file.getframerate(), file.readframes(len(sound))
    except (wave.Error, EOFError) as e:
        raise VoiceError("The natural voice sent no sound.") from e
    whole = io.BytesIO()
    with wave.open(whole, "wb") as file:
        file.setnchannels(channels)
        file.setsampwidth(width)
        file.setframerate(rate)
        file.writeframes(samples)
    return whole.getvalue()
