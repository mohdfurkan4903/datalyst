"""Asking by voice: speech to text, and answers read aloud."""

import pytest

from datalyst.config import Settings
from datalyst.core.exceptions import (
    ConfigurationError,
    LLMRateLimitedError,
    SpeechToTextError,
)
from datalyst.llm.speech import MAX_AUDIO_BYTES, speech_service, transcribe, voice_ready
from datalyst.services.configuration import check_connection
from datalyst.services.public_errors import public_message
from tests.speech_server import SpeechServer, recording
from tests.unit.test_ui import FakeClient, _page
from ui.speech import spoken_answer
from ui.speech.words import say_time


@pytest.fixture
def server():
    server = SpeechServer()
    yield server
    server.close()


def _settings(server: SpeechServer, **more) -> Settings:
    return Settings(
        voice_provider="local",
        voice_model="whisper",
        voice_base_url=server.url,
        llm_max_retries=0,
        **more,
    )


@pytest.fixture(autouse=True)
def no_keys(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)


def test_the_question_models_provider_and_key_are_reused():
    groq = speech_service(Settings(llm_provider="groq", llm_api_key="k"))
    assert groq.model == "whisper-large-v3-turbo" and groq.api_key == "k"
    assert groq.base_url == "https://api.groq.com/openai/v1"
    openai = speech_service(Settings(llm_api_key="k"))
    assert openai.model == "gpt-transcribe" and openai.base_url is None


@pytest.mark.parametrize(
    "settings",
    [
        {},  # no key
        {"llm_api_key": "k", "voice_enabled": False},
        {"llm_provider": "anthropic", "llm_api_key": "k"},
        # Another provider's key is never sent along.
        {"llm_provider": "anthropic", "llm_api_key": "k", "voice_provider": "openai"},
        {"llm_api_key": "k", "voice_provider": "groq"},
        {"voice_provider": "local", "voice_model": "whisper"},
        {"voice_provider": "local", "voice_base_url": "http://x/v1"},
    ],
)
def test_voice_is_off_until_it_can_work(settings):
    assert not voice_ready(Settings(**settings))
    with pytest.raises(ConfigurationError, match="not set up"):
        transcribe(Settings(**settings), recording(), "a.wav")


def test_a_recording_becomes_text(server):
    server.text = "  How many\n orders? "
    text = transcribe(
        _settings(server, voice_language="hi", voice_api_key="key"),
        recording(),
        "a.wav",
        ["order_items", "app.events"],
    )
    assert text == "How many orders?"
    [sent] = server.requests
    assert sent["path"] == "/v1/audio/transcriptions"
    assert sent["key"] == "Bearer key"
    assert sent["prompt"] == "order items, app events"
    assert (sent["model"], sent["language"]) == ("whisper", "hi")
    assert sent["file"].startswith(b"RIFF")


def test_hints_stay_short(server):
    transcribe(
        _settings(server), recording(), "a.wav", [f"table_{i}" for i in range(900)]
    )
    assert len(server.requests[0]["prompt"]) <= 600


@pytest.mark.parametrize(
    ("audio", "name", "message"),
    [
        (b"", "a.wav", "didn't hear"),
        (recording(loudness=50), "a.wav", "didn't hear"),
        (recording(seconds=0.1), "a.wav", "didn't hear"),
        (recording(seconds=301, rate=8000), "a.wav", "too long"),
        (b"x" * (MAX_AUDIO_BYTES + 1), "a.mp3", "too long"),
        (b"not audio", "a.wav", "could not be read"),
        (b"RIFF\x00\x00\x00\x00WAVE", "a.wav", "could not be read"),
        (b"x", "a.exe", "Send audio as"),
        (b"x", "", "Send audio as"),
    ],
)
def test_recordings_that_cannot_be_questions_are_not_sent(server, audio, name, message):
    with pytest.raises(ConfigurationError, match=message):
        transcribe(_settings(server), audio, name)
    assert server.requests == []


@pytest.mark.parametrize("text", ["", " . ", "…"])
def test_no_words_means_nothing_was_heard(server, text):
    server.text = text
    with pytest.raises(ConfigurationError, match="didn't hear"):
        transcribe(_settings(server), recording(), "a.wav")


def test_provider_failures(server):
    server.status = 429
    with pytest.raises(LLMRateLimitedError):
        transcribe(_settings(server), recording(), "a.wav")
    server.status = 401
    with pytest.raises(SpeechToTextError) as failure:
        transcribe(_settings(server), recording(), "a.wav")
    assert "under Advanced, Voice" in public_message(failure.value)


def test_the_settings_page_can_test_it(server):
    server.text = ""  # humming holds no words: still a working service
    assert check_connection(_settings(server), "voice")["ok"] is True
    server.status = 401
    assert check_connection(_settings(server), "voice")["ok"] is False
    assert check_connection(Settings(), "voice")["ok"] is False


def _answer(columns, rows, **more):
    return {"result": {"columns": columns, "rows": rows, **more}}


@pytest.mark.parametrize(
    ("answer", "said"),
    [
        (_answer(["total_revenue"], [[1234.5]]), "Total revenue: 1,234.5."),
        (_answer(["n"], [["1234.50"]]), "N: 1,234.5."),
        (_answer(["n"], [[None]]), "N: nothing."),
        (_answer(["year"], [[2025]]), "Year: 2025."),
        (_answer(["x"], []), "Nothing matched your question."),
        (
            _answer(["name", "last_order"], [["Acme", "2025-01-31T00:00:00"]]),
            "Name: Acme, Last order: 31 January 2025.",
        ),
        (
            _answer(["at"], [["2025-01-31T14:05:00"]]),
            "At: 31 January 2025 at 14:05.",
        ),
        (
            _answer(["c", "n"], [["DE", 5], ["FR", 3]]),
            "2 results. DE, 5; FR, 3.",
        ),
        (
            _answer(["c"], [[f"c{i}"] for i in range(1000)], truncated=True),
            "More than 1,000 results. The first 3: c0; c1; c2.",
        ),
        ({"noted": True}, "Got it. I'll follow this for the rest of this chat."),
        ({"error": "Declined: read-only access only"}, "read-only access only"),
        (
            {"error": "syntax error at line 3"},
            "Sorry, I couldn't answer that. The details are on the screen.",
        ),
        ({"memory_notes": ["Remembered: x"]}, "Remembered: x"),
    ],
)
def test_what_is_read_aloud(answer, said):
    assert spoken_answer(answer) == said


def test_long_values_are_cut():
    said = spoken_answer(_answer(["note"], [["word " * 500, "x"]]) | {})
    assert len(said.split()) > 0
    many = spoken_answer(_answer(["a", "b"], [["word " * 500, "x"]]))
    assert len(many.split()) < 70 and "more on the screen" in many


def test_values_cannot_leave_the_script():
    from ui.speech import speak

    test = _page(
        FakeClient(), lambda: speak("</script><img src=x onerror=alert(1)>")
    ).run()
    assert not test.exception
    html = test.get("html")[0].proto.body
    assert "<img" not in html and html.count("</script>") == 1


def _months(*values, start=1):
    return [[f"2025-{i:02}", v] for i, v in enumerate(values, start)]


@pytest.mark.parametrize(
    ("answer", "said"),
    [
        (
            _answer(["month", "total_sales"], _months(10, 40, 90, 60)),
            (
                "Total sales went up from 10 to 60 between January 2025 and April 2025. "
                "The highest is March 2025, with 90, and the lowest is January 2025, "
                "with 10. The chart is on the screen."
            ),
        ),
        (
            # Newest first in the result; told from the start all the same.
            _answer(["month", "sales"], _months(90, 40, 30, 20)[::-1]),
            (
                "Sales went down from 90 to 20 between January 2025 and April 2025. "
                "The highest is January 2025, with 90, and the lowest is April 2025, "
                "with 20. The chart is on the screen."
            ),
        ),
        (
            _answer(["month", "sales"], _months(100, 150, 80, 101)),
            (
                "Sales ended about where it started, at 101 between January 2025 and "
                "April 2025. The highest is February 2025, with 150, and the lowest is "
                "March 2025, with 80. The chart is on the screen."
            ),
        ),
        (
            _answer(
                ["country", "orders"], [["DE", 5], ["FR", 3], ["IN", 9], ["US", 4]]
            ),
            (
                "Orders by country. The highest is IN, with 9, and the lowest is FR, "
                "with 3. The table is on the screen."
            ),
        ),
        (
            _answer(["month", "sales"], _months(7, 7, 7, 7)),
            "Sales is 7 for all 4 results. The chart is on the screen.",
        ),
        (
            _answer(["month", "sales"], _months(1, 2, 3, 4), truncated=True),
            (
                "Sales, in the first 4 results. The highest is April 2025, with 4, and "
                "the lowest is January 2025, with 1. The chart is on the screen."
            ),
        ),
        (
            _answer(["month", "sales"], _months(None, 2, 3, 4, 8)),
            (
                "Sales went up from 2 to 8 between February 2025 and May 2025. The "
                "highest is May 2025, with 8, and the lowest is February 2025, with 2. "
                "The chart is on the screen."
            ),
        ),
        (
            _answer(["month", "loss"], _months(-10, -5, -7, -2)),
            (
                "Loss went up from -10 to -2 between January 2025 and April 2025. The "
                "highest is April 2025, with -2, and the lowest is January 2025, with "
                "-10. The chart is on the screen."
            ),
        ),
    ],
)
def test_a_chart_is_described(answer, said):
    assert spoken_answer(answer) == said


@pytest.mark.parametrize(
    "answer",
    [
        # Two lines, two measures, repeated labels: more than a sentence can tell.
        _answer(["month", "shop", "sales"], [["2025-01", s, 1] for s in "abcd"]),
        _answer(
            ["month", "sales", "cost"], [[f"2025-0{i}", i, i] for i in range(1, 6)]
        ),
        _answer(["city", "sales"], [["Rome", 1], ["Rome", 2], ["Bonn", 3], ["Ulm", 4]]),
        _answer(["month", "sales"], _months(1, None, None, None, None)),
    ],
)
def test_other_charts_are_read_as_rows(answer):
    said = spoken_answer(answer)

    assert "highest" not in said and "results. The first 3" in said


@pytest.mark.parametrize(
    ("value", "said"),
    [
        ("202503", "March 2025"),
        ("2025-Q2", "quarter 2 of 2025"),
        ("2025-W07", "week 7 of 2025"),
        ("20250131", "31 January 2025"),
        ("2025-01-31T00:00:00", "31 January 2025"),
        (2025, "2025"),
        ("20259999", "2025-99-99"),
    ],
)
def test_points_in_time_are_said_as_people_say_them(value, said):
    assert say_time(value) == said
