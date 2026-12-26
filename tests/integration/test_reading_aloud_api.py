"""Reading answers aloud, over the API."""

import pytest

from tests.voice_server import VoiceServer


@pytest.fixture
def voice(api, admin):
    server = VoiceServer()
    body = {"values": {"reading.url": server.url}, "reset": []}
    assert api.put("/api/settings", headers=admin, json=body).status_code == 200
    yield server
    server.close()


def _read(api, headers, text="You have 12 orders."):
    return api.post("/api/read-aloud", headers=headers, json={"text": text})


def test_everyone_signed_in_can_listen(api, analyst, voice):
    assert api.get("/api/auth/me", headers=analyst).json()["natural_voice"] is True
    reply = _read(api, analyst)
    assert reply.status_code == 200
    assert reply.headers["content-type"] == "audio/wav"
    assert reply.headers["cache-control"] == "no-store"
    assert reply.content.startswith(b"RIFF")
    assert voice.requests[0]["text"] == "You have twelve orders."


def test_without_signing_in_nothing_is_read(api, voice):
    assert _read(api, {}).status_code == 401
    assert voice.requests == []


def test_texts_that_are_empty_or_too_long_are_refused(api, analyst, voice):
    assert _read(api, analyst, "").status_code == 422
    assert _read(api, analyst, "a" * 1001).status_code == 422
    assert voice.requests == []


def test_not_set_up_or_broken_it_says_so(api, admin, analyst, voice):
    voice.status = 500
    broken = _read(api, analyst)
    assert broken.status_code == 502
    assert "natural voice" in broken.json()["error"]["message"]
    off = {"values": {"reading.enabled": False}, "reset": []}
    assert api.put("/api/settings", headers=admin, json=off).status_code == 200
    assert api.get("/api/auth/me", headers=analyst).json()["natural_voice"] is False
    assert _read(api, analyst).status_code == 400


def test_an_admin_can_test_it(api, admin, analyst, voice):
    ask = {"target": "reading"}
    result = api.post("/api/settings/test", headers=admin, json=ask).json()
    assert result["ok"] is True and result["detail"].startswith("Alba read")
    voice.status = 500
    result = api.post("/api/settings/test", headers=admin, json=ask).json()
    assert result["ok"] is False and "did not answer" in result["detail"]
    refused = api.post("/api/settings/test", headers=analyst, json=ask)
    assert refused.status_code == 403


def test_an_unknown_speaker_is_refused(api, admin, voice):
    body = {"values": {"reading.speaker": "nobody"}, "reset": []}
    assert api.put("/api/settings", headers=admin, json=body).status_code == 400


def test_a_speaker_can_be_heard_without_choosing_it(api, admin, voice):
    def read(**body):
        return api.post("/api/read-aloud", headers=admin, json={"text": "Hi", **body})

    assert read(speaker="jane").status_code == read().status_code == 200
    assert [each["voice_url"] for each in voice.requests] == ["jane", "alba"]
    assert read(speaker="https://example.com/voice.wav").status_code == 422
    assert len(voice.requests) == 2
