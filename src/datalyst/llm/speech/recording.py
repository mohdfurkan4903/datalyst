"""Finds recordings that hold no question before they are sent anywhere."""

import io
import sys
import wave
from array import array
from dataclasses import dataclass

from datalyst.core.exceptions import ConfigurationError

AUDIO_TYPES = ("wav", "mp3", "m4a", "mp4", "webm", "ogg", "flac")
MAX_AUDIO_BYTES = 10 * 1024 * 1024
MAX_SECONDS = 300
MIN_SECONDS = 0.3
# A recording that never gets louder than this share of full scale holds no
# speech. Speech models make up words for silence, so it isn't sent.
QUIET = 0.01
FULL_SCALE = 2**15

NOTHING_HEARD = "I didn't hear anything. Check the microphone and try again."
TOO_LONG = "That recording is too long. Keep it under 5 minutes."

HUM_RATE = 16_000
HUM_LOUDNESS = 8000


@dataclass(frozen=True)
class _WavFile:
    bytes_per_sample: int
    seconds: float
    sound: bytes


def audio_type(filename: str) -> str:
    extension = filename.rpartition(".")[2].lower()
    if extension not in AUDIO_TYPES:
        raise ConfigurationError(f"Send audio as one of: {', '.join(AUDIO_TYPES)}.")
    return extension


def refuse_without_question(audio: bytes, type_of_audio: str) -> None:
    """Refuses a recording that is too long, empty, silent or broken. Only a WAV can
    be looked into; the service decides about the others."""
    if len(audio) > MAX_AUDIO_BYTES:
        raise ConfigurationError(TOO_LONG)
    if not audio:
        raise ConfigurationError(NOTHING_HEARD)
    if type_of_audio != "wav":
        return
    wav = _read_wav(audio)
    if wav.seconds > MAX_SECONDS:
        raise ConfigurationError(TOO_LONG)
    if wav.seconds < MIN_SECONDS or _is_silent(wav):
        raise ConfigurationError(NOTHING_HEARD)


def _read_wav(audio: bytes) -> _WavFile:
    try:
        with wave.open(io.BytesIO(audio)) as file:
            bytes_per_sample = file.getsampwidth()
            sound = file.readframes(file.getnframes())
            bytes_per_second = (
                bytes_per_sample * file.getnchannels() * file.getframerate()
            )
            return _WavFile(bytes_per_sample, len(sound) / bytes_per_second, sound)
    except (wave.Error, EOFError, ZeroDivisionError) as e:
        raise ConfigurationError("That recording could not be read.") from e


def _is_silent(wav: _WavFile) -> bool:
    if wav.bytes_per_sample != 2:
        return False  # can't tell: let the service decide
    whole_samples = wav.sound[: len(wav.sound) // 2 * 2]
    samples = _in_byte_order_of_wav(array("h", whole_samples))
    return max(map(abs, samples)) < QUIET * FULL_SCALE


def one_second_of_humming() -> bytes:
    """A recording that isn't silent and holds no words."""
    samples = array(
        "h",
        (
            HUM_LOUDNESS if place // 40 % 2 else -HUM_LOUDNESS
            for place in range(HUM_RATE)
        ),
    )
    recording = io.BytesIO()
    with wave.open(recording, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(HUM_RATE)
        file.writeframes(_in_byte_order_of_wav(samples).tobytes())
    return recording.getvalue()


def _in_byte_order_of_wav(samples: array) -> array:
    """To or from it: a WAV has the low byte first, on every computer."""
    if sys.byteorder == "big":
        samples.byteswap()
    return samples
