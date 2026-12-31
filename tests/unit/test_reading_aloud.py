"""The natural voice: how a text is said, and what is asked of the voice service."""

import asyncio
import time

import pytest

from datalyst.api.breaking_off import while_heard
from datalyst.config import Settings
from datalyst.core.exceptions import ConfigurationError, VoiceError
from datalyst.llm.reading_aloud import can_read_aloud, check_voice, read_aloud, voice
from datalyst.llm.reading_aloud.numbers import (
    ordinal_in_words,
    whole_in_words,
    year_in_words,
)
from datalyst.llm.reading_aloud.spoken_text import as_spoken
from tests.voice_server import VoiceServer, sound_of_unknown_length


@pytest.fixture
def service():
    server = VoiceServer()
    yield server
    server.close()


def _settings(service, **options):
    return Settings(reading_url=service.url, **options)


@pytest.mark.parametrize(
    ("written", "said"),
    [
        ("You have 2,000 orders.", "You have two thousand orders."),
        ("1,00,000 rupees", "one hundred thousand rupees"),
        ("up 74.9% to 3.0", "up seventy-four point nine percent to three"),
        ("0.0042", "zero point zero zero four two"),
        ("-500 and −3.5", "minus five hundred and minus three point five"),
        ("5 – 7", "five – seven"),
        ("$18.66", "eighteen dollars and sixty-six cents"),
        ("$1.01 or £1.01", "one dollar and one cent or one pound and one penny"),
        ("€0.50", "fifty cents"),
        ("$1.5", "one dollar and fifty cents"),
        ("$4.2 million", "four point two million dollars"),
        ("₹63,982", "sixty-three thousand nine hundred eighty-two rupees"),
        ("38.26 USD", "thirty-eight point two six US dollars"),
        ("INR 5", "INR five"),
        ("in 2026 and 1907", "in twenty twenty-six and nineteen oh seven"),
        ("2,026 orders", "two thousand twenty-six orders"),
        ("2026-08-14", "the fourteenth of August twenty twenty-six"),
        ("on 5 January", "on the fifth of January"),
        ("on May 21", "on May twenty-first"),
        ("2026-13-45", "2026-13-45"),
        ("99 May", "ninety-nine May"),
        ("A-123 1E5 007 10:30 1.2.3 v2.0 1st", "A-123 1E5 007 10:30 1.2.3 v2.0 1st"),
        ("1234567890123456789", "1234567890123456789"),
        ("**Bold** 😀 A & B <x>", "Bold A and B x"),
        ("", ""),
    ],
)
def test_figures_are_written_as_they_are_said(written, said):
    assert as_spoken(written) == said


def test_numbers_in_words():
    assert whole_in_words(0) == "zero"
    assert whole_in_words(1_000_015) == "one million fifteen"
    assert whole_in_words(999_999_999_999_999).startswith("nine hundred ninety-nine tr")
    assert [year_in_words(year) for year in (1900, 2000, 2009, 2010)] == [
        "nineteen hundred",
        "two thousand",
        "two thousand nine",
        "twenty ten",
    ]
    assert [ordinal_in_words(day) for day in (1, 12, 20, 22, 30)] == [
        "first",
        "twelfth",
        "twentieth",
        "twenty-second",
        "thirtieth",
    ]


def test_the_first_part_comes_before_the_rest_is_read(service):
    service.seconds_between_parts = 0.3
    parts = read_aloud(_settings(service), "You have 12 orders.")
    started = time.monotonic()
    first = next(parts)
    assert time.monotonic() - started < 0.1 and len(first) < len(service.sound)
    assert first + b"".join(parts) == service.sound
    assert service.requests == [
        {"path": "/tts", "text": "You have twelve orders.", "voice_url": "alba"}
    ]


def test_the_chosen_speaker_reads(service):
    settings = _settings(service, reading_speaker="mary")
    # Longer than a busy computer takes, or the voice counts as too slow.
    service.sound = sound_of_unknown_length(seconds=30)
    assert check_voice(settings).startswith("Mary read a sentence")
    assert service.requests[0]["voice_url"] == "mary"


def test_another_speaker_can_read_once(service):
    settings = _settings(service)
    list(read_aloud(settings, "Hello", speaker="jane"))
    list(read_aloud(settings, "Hello"))
    assert [each["voice_url"] for each in service.requests] == ["jane", "alba"]


def test_only_the_offered_speakers_can_be_chosen():
    with pytest.raises(ValueError, match="reading_speaker"):
        Settings(reading_speaker="https://example.com/voice.wav")


def test_off_or_without_an_address_nothing_is_sent(service):
    off = _settings(service, reading_enabled=False)
    for settings in (off, Settings()):
        assert not can_read_aloud(settings)
        with pytest.raises(ConfigurationError, match="not set up"):
            read_aloud(settings, "Hello")
    with pytest.raises(ConfigurationError, match="nothing to read"):
        read_aloud(_settings(service), "😀 ***")
    assert service.requests == []


def test_a_voice_that_fails_says_so(service):
    service.status = 500
    with pytest.raises(VoiceError, match="did not answer"):
        read_aloud(_settings(service), "Hello")
    service.status = 200
    for sound in (b"not a sound", b""):
        service.sound = sound
        with pytest.raises(VoiceError, match="sent no sound"):
            read_aloud(_settings(service), "Hello")
    service.sound = sound_of_unknown_length(0)
    with pytest.raises(VoiceError, match="sent no sound"):
        check_voice(_settings(service))
    for address in ("http://127.0.0.1:9", "no address", "http://[broken"):
        with pytest.raises(VoiceError, match="did not answer"):
            read_aloud(Settings(reading_url=address), "Hello")


def test_a_voice_that_never_ends_is_left(service, monkeypatch):
    monkeypatch.setattr(voice, "SECONDS_IN_ALL", 0.0)
    parts = read_aloud(_settings(service), "Hello")
    with pytest.raises(VoiceError, match="too slow"):
        list(parts)


def test_a_voice_that_falls_silent_is_not_waited_for(service, monkeypatch):
    monkeypatch.setattr(voice, "SECONDS_BETWEEN_PARTS", 0.1)
    service.seconds_between_parts = 0.5
    parts = read_aloud(_settings(service), "Hello")
    with pytest.raises(VoiceError, match="did not answer"):
        list(parts)


def test_the_check_notices_a_voice_slower_than_speech(service):
    service.seconds_between_parts = 0.4  # twice, for half a second of sound
    with pytest.raises(VoiceError, match="too slow"):
        check_voice(_settings(service))


@pytest.mark.parametrize(("has_left", "heard"), [(False, [b"a", b"b"]), (True, [])])
def test_the_voice_is_free_again_when_nobody_listens(has_left, heard):
    class FakeRequest:
        async def is_disconnected(self):
            return has_left

    ended = []

    def parts():
        try:
            yield b"a"
            yield b"b"
        finally:
            ended.append(True)

    async def listen():
        return [part async for part in while_heard(parts(), FakeRequest())]

    assert asyncio.run(listen()) == heard
    assert ended == [True]


def test_a_slow_listener_does_not_hold_up_the_voice(service):
    """It reads for one person at a time, and others would wait."""
    service.sound = sound_of_unknown_length(200)  # more than the network holds
    parts = read_aloud(_settings(service), "Hello")
    assert service.is_done.wait(timeout=5)  # though only one part was taken
    assert b"".join(parts) == service.sound


@pytest.mark.parametrize(
    ("written", "said"),
    [
        ("From 2026-09 to 2026-11.", "From September 2026 to November 2026."),
        ("2026-12 isn't over yet", "December 2026 isn't over yet"),
        ("in 2026-Q3", "in the third quarter of 2026"),
        ("in 2026-W09", "in week nine of 2026"),
        ("$1.5M", "one point five million dollars"),
        ("€2B in sales", "two billion euros in sales"),
        ("50k orders", "fifty thousand orders"),
        ("50K orders", "fifty thousand orders"),
        ("-$5.20", "minus five dollars and twenty cents"),
    ],
)
def test_months_and_short_amounts_are_said_in_full(written, said):
    year = as_spoken("2026")
    assert as_spoken(written) == said.replace("2026", year)


@pytest.mark.parametrize(
    "code", ["2026-13", "A-2026-09", "2026-09-X", "5M-X", "M5", "5Mb", "5 M"]
)
def test_codes_are_not_taken_for_months_or_amounts(code):
    assert not {"million", "September", "quarter"} & set(as_spoken(code).split())
