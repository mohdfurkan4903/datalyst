import struct
import time
from collections.abc import Generator
from contextlib import closing
from queue import SimpleQueue
from threading import Event, Thread

import httpx

from datalyst.config import Settings
from datalyst.core.exceptions import ConfigurationError, VoiceError
from datalyst.llm.reading_aloud.spoken_text import as_spoken

LONGEST_TEXT = 1000
SECONDS_TO_CONNECT = 2.0
# After this silence the browser's own voice reads it.
SECONDS_BETWEEN_PARTS = 5.0
SECONDS_IN_ALL = 120.0
SAMPLE = "This is how answers sound. Sales went up by 12% to $4.2 million."
HEADER_LENGTH = 44  # of a WAV file; the samples follow, two bytes each


def can_read_aloud(settings: Settings) -> bool:
    return bool(settings.reading_enabled and settings.reading_url)


def read_aloud(
    settings: Settings, text: str, speaker: str | None = None
) -> Generator[bytes]:
    """The text as sound (WAV), read by the chosen speaker or by another one. Its parts
    come while the rest is still being read, so the header can't tell the length."""
    if not can_read_aloud(settings):
        raise ConfigurationError("The natural voice is not set up.")
    spoken = as_spoken(text)
    if not any(character.isalnum() for character in spoken):
        raise ConfigurationError("There is nothing to read.")
    parts = _at_full_speed(
        _receive(settings, spoken, speaker or settings.reading_speaker)
    )
    # Taken now, so that a voice that is missing is known before anything is sent.
    first = next(parts, b"")
    if not first.startswith(b"RIFF"):
        raise VoiceError("The natural voice sent no sound.")
    return _starting_with(first, parts)


def _starting_with(first: bytes, parts: Generator[bytes]) -> Generator[bytes]:
    with closing(parts):
        yield first
        yield from parts


def check_voice(settings: Settings) -> str:
    started = time.monotonic()
    sound = b"".join(read_aloud(settings, SAMPLE))
    seconds_taken = time.monotonic() - started
    if len(sound) <= HEADER_LENGTH:
        raise VoiceError("The natural voice sent no sound.")
    [rate] = struct.unpack_from("<I", sound, 24)
    seconds = (len(sound) - HEADER_LENGTH) / 2 / rate
    if seconds_taken > seconds:
        raise VoiceError(
            "The natural voice is too slow on this server: it makes pauses."
        )
    speaker = settings.reading_speaker.capitalize()
    return f"{speaker} read a sentence of {seconds:.0f} seconds"


def _at_full_speed(parts: Generator[bytes]) -> Generator[bytes]:
    """Takes each part as soon as it is there. The voice reads for one person at a time,
    so someone with a slow connection would hold up all others."""
    taken: SimpleQueue[bytes | Exception | None] = SimpleQueue()
    has_left = Event()

    def take() -> None:
        try:
            with closing(parts):
                for part in parts:
                    taken.put(part)
                    if has_left.is_set():
                        return
            taken.put(None)
        except Exception as error:  # noqa: BLE001 (raised where the parts are used)
            taken.put(error)

    Thread(target=take, daemon=True).start()
    try:
        while (part := taken.get()) is not None:
            if isinstance(part, Exception):
                raise part
            yield part
    finally:
        has_left.set()


def _receive(settings: Settings, spoken: str, speaker: str) -> Generator[bytes]:
    address = f"{(settings.reading_url or '').rstrip('/')}/tts"
    form = {"text": spoken, "voice_url": speaker}
    limits = httpx.Timeout(SECONDS_BETWEEN_PARTS, connect=SECONDS_TO_CONNECT)
    started = time.monotonic()
    try:
        with httpx.stream("POST", address, data=form, timeout=limits) as reply:
            reply.raise_for_status()
            for part in reply.iter_bytes():
                yield part
                # It sends little by little, so the limits above never end it.
                if time.monotonic() - started > SECONDS_IN_ALL:
                    raise VoiceError("The natural voice is too slow on this server.")
    except (httpx.HTTPError, httpx.InvalidURL) as e:
        raise VoiceError(
            "The natural voice did not answer. Check that its service is running."
        ) from e
