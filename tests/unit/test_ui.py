import json

import httpx
import pytest

from ui.charts import ChartSpec, choose_chart, looks_temporal, numeric_columns
from ui.client import ApiError, DatalystClient


@pytest.mark.parametrize(
    ("columns", "rows", "expected"),
    [
        (["n"], [[42]], ChartSpec("metric", y=["n"])),
        (
            ["status", "n"],
            [["paid", 3], ["shipped", 5]],
            ChartSpec("bar", x="status", y=["n"]),
        ),
        (
            ["month", "revenue"],
            [["2025-01", 10.5], ["2025-02", 12.0]],
            ChartSpec("line", x="month", y=["revenue"]),
        ),
        (
            ["day", "orders"],
            [["2025-01-01T00:00:00", 3], ["2025-01-02T00:00:00", 4]],
            ChartSpec("line", x="day", y=["orders"]),
        ),
        (
            ["month", "channel", "revenue"],
            [["202501", "WEB", 1.0], ["202501", "APP", 2.0], ["202502", "WEB", 3.0]],
            ChartSpec("line", x="month", y=["revenue"], color="channel"),
        ),
        (
            ["year", "revenue"],
            [[2024, 1.0], [2025, 2.0]],
            ChartSpec("line", x="year", y=["revenue"]),
        ),
        (["name", "email"], [["a", "a@x"], ["b", "b@x"]], ChartSpec("none")),
        (["cust_id", "name"], [[1, "a"], [2, "b"]], ChartSpec("none")),
        (["name", "total"], [["a", 1]], ChartSpec("none")),
        ([], [], ChartSpec("none")),
    ],
)
def test_choose_chart(columns, rows, expected):
    assert choose_chart(columns, rows) == expected


def test_too_many_categories_skip_the_bar_chart():
    rows = [[f"c{i}", i] for i in range(80)]

    assert choose_chart(["name", "n"], rows).kind == "none"


def test_helpers():
    assert numeric_columns(["a", "b", "c"], [[1, "x", None], [2.5, "y", True]]) == ["a"]
    assert looks_temporal("period", ["2025-01", "2025-02"])
    assert not looks_temporal("name", ["alice", "bob"])
    assert looks_temporal("order_year", ["2024", "2025"])


def make_client(handler) -> DatalystClient:
    return DatalystClient("http://api.test", transport=httpx.MockTransport(handler))


def test_login_stores_the_token_and_sends_it():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(
            (request.method, request.url.path, request.headers.get("authorization"))
        )
        if request.url.path == "/api/auth/login":
            assert json.loads(request.content) == {"email": "a@x.io", "password": "pw"}
            return httpx.Response(200, json={"access_token": "tok", "user": {"id": 1}})
        return httpx.Response(200, json=[{"id": 1, "name": "shop"}])

    client = make_client(handler)
    client.login("a@x.io", "pw")
    assert client.sources() == [{"id": 1, "name": "shop"}]
    assert seen == [
        ("POST", "/api/auth/login", None),
        ("GET", "/api/sources", "Bearer tok"),
    ]


def test_api_errors_carry_status_and_message():
    def handler(request):
        return httpx.Response(
            401,
            json={
                "error": {"type": "AuthenticationError", "message": "Sign in first."}
            },
        )

    with pytest.raises(ApiError) as caught:
        make_client(handler).sources()
    assert caught.value.unauthorized
    assert caught.value.message == "Sign in first."


def test_raw_error_bodies_are_never_shown():
    def page(request):
        return httpx.Response(
            502, text="<html>Traceback (most recent call last)</html>"
        )

    with pytest.raises(ApiError) as caught:
        make_client(page).sources()

    assert caught.value.status == 502
    assert "Traceback" not in caught.value.message


def test_no_content_and_unreachable_server():
    assert make_client(lambda r: httpx.Response(204)).delete_source(1) is None

    def down(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(ApiError, match="Cannot reach"):
        make_client(down).sources()


def _setting(name, value=None, source="metastore", is_set=False):
    return {"name": name, "value": value, "source": source, "is_set": is_set}


def _llm(**overrides):
    rows = {
        "llm.provider": _setting("llm.provider", "openai"),
        "llm.model": _setting("llm.model", "gpt-4.1-mini"),
        "llm.api_key": _setting("llm.api_key", None, is_set=True),
        "llm.base_url": _setting("llm.base_url", "https://proxy.example.com/v1"),
    }
    rows.update(overrides)
    return rows


def test_switching_provider_needs_a_new_model():
    from ui.views.settings import switch_provider

    problem, _ = switch_provider("llm", _llm(), {"llm.provider": "groq"}, [])

    assert "Enter the groq model" in problem


def test_switching_provider_needs_a_new_key_not_the_old_one():
    from ui.views.settings import switch_provider

    changes = {"llm.provider": "groq", "llm.model": "openai/gpt-oss-20b"}
    problem, _ = switch_provider("llm", _llm(), changes, [])
    assert "API key for groq" in problem

    removed: list[str] = []
    changes["llm.api_key"] = "new-key"
    problem, notes = switch_provider("llm", _llm(), changes, removed)
    assert problem is None
    assert removed == ["llm.base_url"]
    assert notes == ["The previous provider's base URL was cleared."]


def test_switching_to_a_local_server_drops_the_old_key():
    from ui.views.settings import switch_provider

    removed: list[str] = []
    changes = {"llm.provider": "ollama", "llm.model": "llama3.2"}
    problem, _ = switch_provider("llm", _llm(), changes, removed)

    assert problem is None
    assert set(removed) == {"llm.api_key", "llm.base_url"}


def test_values_pinned_by_environment_are_left_alone():
    from ui.views.settings import switch_provider

    rows = _llm(
        **{
            "llm.model": _setting("llm.model", "gpt-4.1-mini", source="env"),
            "llm.api_key": _setting("llm.api_key", None, source="env", is_set=True),
        }
    )
    removed: list[str] = []
    problem, _ = switch_provider("llm", rows, {"llm.provider": "groq"}, removed)

    assert problem is None
    assert removed == ["llm.base_url"]


def test_clearing_an_optional_provider_clears_its_model():
    from ui.views.settings import switch_provider

    rows = {
        "describe.provider": _setting("describe.provider", "groq"),
        "describe.model": _setting("describe.model", "openai/gpt-oss-20b"),
        "describe.api_key": _setting("describe.api_key", None, is_set=True),
    }
    removed: list[str] = []
    problem, _ = switch_provider("describe", rows, {"describe.provider": ""}, removed)

    assert problem is None
    assert set(removed) == {"describe.model", "describe.api_key"}


def test_other_changes_are_not_touched():
    from ui.views.settings import switch_provider

    removed: list[str] = []
    assert switch_provider("llm", _llm(), {"llm.temperature": 0.2}, removed) == (
        None,
        [],
    )
    assert removed == []


def test_trace_steps_are_shown_as_a_tree_in_time_order():
    from ui.traces import ordered_steps, span_kind, step_label

    def span(span_id, parent, name, started, **attributes):
        return {
            "span_id": span_id,
            "parent_span_id": parent,
            "name": name,
            "started_at": f"2026-12-05T10:00:{started:02d}+00:00",
            "duration_ms": 10,
            "status": "unset",
            "attributes": attributes,
        }

    spans = [
        span("c", "b", "chat m", 2, **{"gen_ai.operation.name": "chat"}),
        span("e", "a", "agent execute", 4),
        span("a", "outside", "question", 0, **{"datalyst.operation": "question"}),
        span("b", "a", "agent generate", 1, **{"datalyst.attempt": 2}),
        span("q", "e", "query postgresql", 5, **{"db.query.text": "SELECT 1"}),
    ]
    steps = ordered_steps(spans)

    assert [(s.span["span_id"], s.depth) for s in steps] == [
        ("a", 0),
        ("b", 1),
        ("c", 2),
        ("e", 1),
        ("q", 2),
    ]
    assert [s.offset_ms for s in steps] == [0, 1000, 2000, 4000, 5000]
    assert [span_kind(s.span) for s in steps] == [
        "Operation",
        "Step",
        "AI call",
        "Step",
        "Database query",
    ]
    assert step_label(steps[1].span) == "Write the query (attempt 2)"
    assert step_label({**spans[0], "status": "error"}) == "AI call"
    assert span_kind({**spans[0], "status": "error"}) == "Error"


def test_the_mcp_address_follows_the_deployment():
    from ui.views.connect import mcp_url

    assert mcp_url("/mcp", "http://localhost:8012") == "http://localhost:8012/mcp"
    assert (
        mcp_url("/mcp", "http://api:8000", "https://data.example.com/connect")
        == "https://data.example.com/mcp"
    )
    assert mcp_url("/mcp", "http://api:8000/", None) == "http://api:8000/mcp"


def test_tool_setups_carry_the_address_and_token():
    from ui.views.connect import snippets

    setups = snippets("https://d.example.com/mcp", "dlst_abc")
    assert set(setups) == {
        "Claude Code",
        "Codex",
        "Cursor",
        "VS Code",
        "Claude Desktop",
    }
    for name, (language, text) in setups.items():
        assert "https://d.example.com/mcp" in text, name
        assert "Bearer dlst_abc" in text, name
        if language == "json":
            json.loads(text)


def test_read_aloud_starts_off_in_each_session():
    from streamlit.testing.v1 import AppTest

    def app():
        import streamlit as st

        from ui.views.ask import _read_aloud_switch, _reads_aloud

        _read_aloud_switch()
        st.session_state["reads"] = _reads_aloud()

    session = AppTest.from_function(app).run()
    assert not session.exception, session.exception
    assert session.toggle(key="read-aloud-switch").value is False
    assert session.session_state["reads"] is False

    session.toggle(key="read-aloud-switch").set_value(True).run()
    assert not session.exception, session.exception
    assert session.toggle(key="read-aloud-switch").value is True
    assert session.session_state["reads"] is True

    session.toggle(key="read-aloud-switch").set_value(False).run()
    assert not session.exception, session.exception
    assert session.toggle(key="read-aloud-switch").value is False
    assert session.session_state["reads"] is False

    fresh = AppTest.from_function(app).run()
    assert not fresh.exception, fresh.exception
    assert fresh.toggle(key="read-aloud-switch").value is False
    assert fresh.session_state["reads"] is False


def test_sign_in_setups_carry_the_address_and_say_who_needs_the_internet():
    from ui.views.connect import is_public, sign_in_steps

    steps = sign_in_steps("https://d.example.com/mcp")
    assert {"ChatGPT", "Claude", "Gemini", "Codex"} <= set(steps)
    assert all("https://d.example.com/mcp" in text for _, text in steps.values())
    assert [name for name, (cloud, _) in steps.items() if cloud] == [
        "ChatGPT",
        "Claude",
        "Gemini",
    ]
    assert is_public("https://d.example.com/mcp")
    for url in (
        "http://d.example.com/mcp",
        "https://localhost:8000/mcp",
        "https://datalyst/mcp",
        "https://datalyst.internal/mcp",
    ):
        assert not is_public(url), url


def _chat_page():
    import streamlit as st

    from ui.views.ask import _chat_bar, _state

    class Client:
        def conversations(self, source_id):
            return [{"id": 7, "title": "Sales"}, {"id": 8, "title": "Stock"}]

        def conversation(self, conversation_id):
            return {"entries": [{"id": conversation_id}]}

    st.session_state.client = Client()
    if not st.session_state.get("elsewhere"):
        _chat_bar(1, _state(1))


def _open_chat(test) -> dict:
    assert not test.exception, test.exception
    return test.session_state["chat_state"][1]


def test_the_open_chat_is_still_open_after_visiting_another_page():
    from streamlit.testing.v1 import AppTest

    test = AppTest.from_function(_chat_page).run()
    assert test.selectbox[0].value is not None  # shows "New chat", not a blank
    test.selectbox[0].select(8).run()
    _open_chat(test)["messages"].append({"role": "user", "text": "hi"})

    test.session_state["elsewhere"] = True
    test.run()
    test.session_state["elsewhere"] = False
    test.run()

    chat = _open_chat(test)
    assert chat["conversation"] == 8 and chat["past"] == [{"id": 8}]
    assert chat["messages"] == [{"role": "user", "text": "hi"}]
    assert test.selectbox[0].value == 8


def test_a_new_chat_can_be_started_and_an_answer_names_it():
    from streamlit.testing.v1 import AppTest

    test = AppTest.from_function(_chat_page).run()
    test.selectbox[0].select(7).run()
    assert _open_chat(test)["past"] == [{"id": 7}]
    test.selectbox[0].select(test.selectbox[0].options.index("New chat")).run()
    assert _open_chat(test)["conversation"] is None and _open_chat(test)["past"] == []
    assert test.selectbox[0].value is not None

    # What asking the first question does.
    _open_chat(test).update(conversation=8, select=8, messages=[{"role": "user"}])
    test.run()
    assert test.selectbox[0].value == 8 and _open_chat(test)["messages"]

    # What deleting a chat, or attaching files, does.
    _open_chat(test).update(conversation=None, select=None, messages=[], past=[])
    test.run()
    assert test.selectbox[0].value is not None
    assert _open_chat(test)["conversation"] is None
