"""The natural voice in the web app: when it reads, and when the browser does."""

import base64

import pytest
from streamlit.runtime.context import ContextProxy

from tests.unit.test_ui import FakeClient, _page
from ui.client import ApiError


def _script(said, **answers):
    from ui.speech import speak

    fake = FakeClient(**answers)
    test = _page(fake, lambda: speak(said)).run(timeout=20)
    assert not test.exception and not test.error
    return test.get("html")[0].proto.body, fake


def _fail(text):
    raise ApiError(502, "The natural voice did not answer.")


READY = {"natural_voice": True}


def test_the_natural_voice_reads():
    script, fake = _script(
        "12 orders", account__me=READY, questions__read_aloud=b"RIFF-sound"
    )
    assert base64.b64encode(b"RIFF-sound").decode() in script
    assert '"12 orders"' in script  # for the browser, should it not play
    assert fake.count("questions__read_aloud") == 1


@pytest.mark.parametrize(
    ("ready", "answer"), [({}, b"RIFF-sound"), (READY, _fail), (READY, b"")]
)
def test_otherwise_the_browser_reads(ready, answer):
    script, _ = _script("12 orders", account__me=ready, questions__read_aloud=answer)
    assert 'address = ""' in script and '"12 orders"' in script


def test_behind_a_proxy_the_browser_gets_the_sound_itself(monkeypatch):
    """So the first words play while the rest is still being read."""
    headers = {"X-Forwarded-Proto": "https"}
    monkeypatch.setattr(ContextProxy, "headers", headers)
    script, fake = _script("12 orders", account__me=READY)
    assert 'address = "/api/read-aloud"' in script and '"12 orders"' in script
    assert "datalyst_session=" in script and "SESSION_COOKIE" not in script
    assert fake.count("questions__read_aloud") == 0
    stopping, _ = _script("", account__me=READY)
    without_voice, _ = _script("12 orders", account__me={})
    assert 'address = ""' in stopping and 'address = ""' in without_voice


def test_each_reading_has_its_own_turn():
    """The page can run a script again when it draws it anew: that must be silent."""
    turns = {
        _script("12 orders", account__me={})[0].split('turn = "')[1].split('"')[0]
        for _ in range(2)
    }
    assert len(turns) == 2 and "THIS_TURN" not in turns


def test_stopping_asks_for_no_sound():
    script, fake = _script("", account__me=READY, questions__read_aloud=b"x")
    assert 'address = ""' in script and 'text = ""' in script
    assert fake.count("questions__read_aloud") == 0


def _options(url):
    def option(key, kind, value, choices=()):
        return {
            "name": f"reading.{key}",
            "section": "reading",
            "section_title": "Reading answers aloud",
            "key": key,
            "description": "About it.",
            "type": kind,
            "value": value,
            "default": value,
            "choices": list(choices),
            "source": "default",
            "is_set": value is not None,
            "env_var": f"DATALYST__READING__{key.upper()}",
        }

    return [
        option("enabled", "boolean", True),
        option("url", "string", url),
        option("speaker", "string", "alba", ("alba", "mary")),
    ]


def test_an_admin_chooses_a_speaker_and_hears_it():
    from ui.views.settings.section import show_section

    fake = FakeClient(
        account__me=READY,
        questions__read_aloud=b"RIFF-sound",
        settings__test={"ok": True, "detail": "Mary read", "duration_ms": 5},
    )
    options = _options("http://voice:8200")
    test = _page(fake, lambda: show_section("reading", options)).run(timeout=20)
    assert test.selectbox[0].options == ["Alba: medium", "Mary: high"]
    test.selectbox[0].select("mary")
    [button] = [each for each in test.button if each.label == "Save and test"]
    button.click().run(timeout=20)
    assert not test.exception
    [update] = [call for call in fake.calls if call[0] == "settings__update"]
    assert update[1][0] == {"reading.speaker": "mary"}
    assert "Mary read" in test.success[-1].value
    assert (
        "RIFF-sound"
        in base64.b64decode(
            test.get("html")[-1].proto.body.split("base64,")[1].split('"')[0]
        ).decode()
    )


def _play(speaker, answer):
    from ui.views.settings.section import show_section

    fake = FakeClient(account__me=READY, questions__read_aloud=answer)
    options = _options("http://voice:8200")
    test = _page(fake, lambda: show_section("reading", options)).run(timeout=20)
    test.selectbox[0].select(speaker)
    [button] = [each for each in test.button if each.label == "Play this voice"]
    button.click().run(timeout=20)
    assert not test.exception
    assert fake.count("settings__update") == fake.count("settings__test") == 0
    assert test.selectbox[0].value == speaker
    return test, fake


def test_a_speaker_can_be_heard_before_it_is_saved():
    test, fake = _play("mary", b"RIFF-mary")
    [heard] = [call for call in fake.calls if call[0] == "questions__read_aloud"]
    assert heard[1][1] == "mary"
    script = test.get("html")[-1].proto.body
    assert base64.b64encode(b"RIFF-mary").decode() in script
    assert "can't be played in this browser" in script  # what the browser would say
    assert "Save to use this voice for everyone" in test.caption[-1].value


def test_the_speaker_in_use_needs_no_saving():
    test, _ = _play("alba", b"RIFF-alba")
    assert not any("Save to use" in caption.value for caption in test.caption)


def test_a_speaker_that_cannot_be_heard_is_not_replaced_by_the_browser():
    def fail(text, speaker):
        raise ApiError(502, "The natural voice did not answer.")

    test, _ = _play("mary", fail)
    assert "did not answer" in test.error[0].value
    assert not test.get("html")


def test_without_a_voice_there_is_nothing_to_test():
    from ui.views.settings.section import show_section

    page = _page(FakeClient(), lambda: show_section("reading", _options(None)))
    labels = [button.label for button in page.run(timeout=20).button]
    assert "Save" in labels and "Play this voice" not in labels
