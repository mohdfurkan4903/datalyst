"""What was entered for one AI provider is not saved for another."""

from tests.unit.test_ui import FakeClient, _page


def option(key, kind="string", **more):
    return {
        "name": f"llm.{key}",
        "key": key,
        "section": "llm",
        "section_title": "AI model",
        "description": key,
        "env_var": f"X_{key}",
        "type": kind,
        "source": "default",
        "value": None,
        "default": None,
        "choices": None,
        "is_set": False,
        **more,
    }


OPTIONS = [
    option("provider", value="groq", choices=["groq", "openai"]),
    option("model", value="a-model"),
    option("api_key", "secret"),
    option("base_url"),
]


def key_field(test):
    return next(f for f in test.text_input if f.key.startswith("setting-llm.api_key"))


def test_a_key_typed_for_one_provider_is_forgotten_with_it():
    from ui.views.settings.section import section_form

    test = _page(FakeClient(), lambda: section_form("llm", OPTIONS)).run()
    assert not test.exception, test.exception
    key_field(test).set_value("typed-for-groq")
    test.selectbox[0].set_value("openai").run()
    assert not test.exception, test.exception
    assert key_field(test).value == ""
