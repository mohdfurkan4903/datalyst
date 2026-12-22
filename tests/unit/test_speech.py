"""Asking by voice: speech to text, and answers read aloud."""

import pytest

from datalyst.config import Settings
from datalyst.core.exceptions import (
    ConfigurationError,
    LLMError,
    LLMRateLimitedError,
)
from datalyst.llm.speech import MAX_AUDIO_BYTES, speech_service, transcribe, voice_ready
from datalyst.services.configuration import check_connection
from tests.speech_server import SpeechServer, recording
from ui.speech import spoken_answer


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
    with pytest.raises(LLMError):
        transcribe(_settings(server), recording(), "a.wav")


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
        (_answer(["x"], []), "There are no results."),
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
    from streamlit.testing.v1 import AppTest

    def app():
        from ui.speech import speak

        speak("</script><img src=x onerror=alert(1)>")

    test = AppTest.from_function(app).run()
    assert not test.exception
    html = test.get("html")[0].proto.body
    assert "<img" not in html and html.count("</script>") == 1
