"""The natural voice in the web app: when it reads, and when the browser does."""

import base64

import pytest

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
    assert 'recording = ""' in script and '"12 orders"' in script


def test_stopping_asks_for_no_sound():
    script, fake = _script("", account__me=READY, questions__read_aloud=b"x")
    assert 'recording = ""' in script and 'text = ""' in script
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
    assert test.selectbox[0].options == ["Alba", "Mary"]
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
            test.get("html")[-1].proto.body.split("recording = ")[1].split('"')[1]
        ).decode()
    )


def test_without_a_voice_there_is_nothing_to_test():
    from ui.views.settings.section import show_section

    page = _page(FakeClient(), lambda: show_section("reading", _options(None)))
    assert "Save" in [button.label for button in page.run(timeout=20).button]
