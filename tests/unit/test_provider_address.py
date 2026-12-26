"""Another AI provider starts without the old one's server address."""

import pytest

from tests.unit.test_ui import FakeClient, _page

OLD = "https://proxy.example.com/v1"


def _option(key, value, kind="text", **more):
    return {
        "name": f"llm.{key}",
        "key": key,
        "section": "llm",
        "section_title": "AI model",
        "description": "",
        "env_var": f"DATALYST_LLM_{key.upper()}",
        "type": kind,
        "value": value,
        "default": None,
        "source": "metastore",
        "choices": None,
        "is_set": bool(value),
        **more,
    }


@pytest.mark.parametrize("typed", [None, OLD])
def test_the_old_address_is_kept_only_when_it_is_typed_again(typed):
    def body():
        import streamlit as st

        from ui.views.settings.section import section_form

        section_form("llm", st.session_state.options)

    options = [
        _option("provider", "openai", choices=["openai", "vllm"]),
        _option("model", "gpt"),
        _option("base_url", OLD),
    ]
    fake = FakeClient(settings__update={})
    test = _page(fake, body)
    test.session_state["options"] = options
    test.run()
    assert not test.exception, test.exception

    def field(name):
        return next(f for f in test.text_input if f"llm.{name}" in f.key)

    assert field("base_url").value == OLD
    test.selectbox[0].set_value("vllm").run()
    assert field("base_url").value == field("model").value == ""
    field("model").set_value("qwen")
    if typed:
        field("base_url").set_value(typed)
    next(b for b in test.button if b.label == "Save and test").click().run()
    assert not test.exception, test.exception
    changes, removed = next(a for n, a, _ in fake.calls if n == "settings__update")
    assert changes["llm.model"] == "qwen"
    assert changes.get("llm.base_url") == typed
    assert removed == ([] if typed else ["llm.base_url"])
