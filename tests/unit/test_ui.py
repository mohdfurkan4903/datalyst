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


def _page(fake, body):
    """Run ``body`` as a page whose API client is ``fake``."""
    from streamlit.testing.v1 import AppTest

    def app(fake, body):
        import streamlit as st

        st.session_state.client = fake
        st.session_state.admin = True
        st.session_state.user = {"id": 1, "email": "a@x.io", "role": "admin"}
        body()

    return AppTest.from_function(app, kwargs={"fake": fake, "body": body})


class FakeClient:
    """Answers every call with an empty list unless told otherwise, and keeps them."""

    def __init__(self, **answers):
        self.answers = answers
        self.calls = []

    def __getattr__(self, name):
        def method(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            answer = self.answers.get(name, [])
            return answer(*args, **kwargs) if callable(answer) else answer

        return method

    def count(self, name):
        return sum(1 for call in self.calls if call[0] == name)


SHOP = {"id": 1, "name": "shop", "kind": "postgresql", "status": "ready"}


@pytest.mark.parametrize("voice", [False, True])
def test_a_question_can_be_asked_with_and_without_voice(voice):
    from ui.views.ask import render

    fake = FakeClient(
        sources=[SHOP],
        me={"voice": voice},
        ask={"id": 5, "result": {"columns": ["n"], "rows": [[3]], "row_count": 1}},
    )
    test = _page(fake, render).run()
    test.chat_input[0].set_value("how many orders").run()

    assert not test.exception, test.exception
    assert fake.count("ask") == 1
    assert test.metric[0].value == "3"


def test_columns_with_the_same_name_can_be_shown_and_read_aloud():
    from ui.charts import unique_names
    from ui.results import show_result
    from ui.speech import spoken_answer

    assert unique_names(["name", "name", "id", "name"]) == [
        "name",
        "name (2)",
        "id",
        "name (3)",
    ]
    assert unique_names(["a", "a", "a (2)"]) == ["a", "a (3)", "a (2)"]
    assert unique_names(["a (2)", "a", "a"]) == ["a (2)", "a", "a (3)"]

    for rows in ([["Ana", "Tea"], ["Bo", "Cup"]], [["Ana", i] for i in range(5)]):
        result = {"columns": ["name", "name"], "rows": rows, "row_count": len(rows)}
        test = _page(FakeClient(), lambda r=result: show_result(r, "k")).run()
        assert not test.exception, test.exception
        assert list(test.dataframe[0].value.columns) == ["name", "name (2)"]
        assert spoken_answer({"result": result})


class _Upload:
    name = "sales.csv"

    def getvalue(self):
        return b"a,b\n1,2\n"


@pytest.mark.parametrize(
    ("kind", "button", "sent"),
    [
        ("files", "Upload", "add_source_file"),
        ("sqlite-upload", "Replace", "replace_database"),
    ],
)
def test_a_file_is_sent_once_and_only_when_asked(monkeypatch, kind, button, sent):
    import streamlit as st

    from ui.views.sources import upload_panel

    # The browser keeps the chosen file, so every redraw sees it again.
    monkeypatch.setattr(st, "file_uploader", lambda *a, **k: _Upload())
    fake = FakeClient(
        me={}, source_database=None, **{sent: {"ok": True}}, source_files=[]
    )
    test = _page(fake, lambda: upload_panel({"id": 4, "kind": kind})).run()
    assert fake.count(sent) == 0

    next(b for b in test.button if b.label == button).click().run()
    assert not test.exception, test.exception
    assert fake.count(sent) == 1
    test.run()
    assert fake.count(sent) == 1


def test_a_picked_row_stays_the_same_item_when_the_rows_change(monkeypatch):
    from types import SimpleNamespace

    import pandas as pd
    import streamlit as st

    from ui.traces import pick_row

    state, table = {}, {}

    def dataframe(frame, *, key, on_select, **options):
        table.update(key=key, click=on_select)
        # Streamlit keeps the picked position under the table's key.
        return state.get(key) or SimpleNamespace(selection=SimpleNamespace(rows=[]))

    monkeypatch.setattr(st, "session_state", state)
    monkeypatch.setattr(st, "dataframe", dataframe)

    def draw(items, key="traces:any"):
        return pick_row(pd.DataFrame({"x": items}), items, key)

    def click(*rows):
        state[table["key"]] = SimpleNamespace(
            selection=SimpleNamespace(rows=list(rows))
        )
        table["click"]()

    assert draw(["a", "b", "c"]) is None
    click(1)
    assert draw(["a", "b", "c"]) == "b"
    assert draw(["new", "a", "b", "c"]) == "b"  # a newer trace arrived on top
    assert draw(["new", "a", "b", "c"]) == "b"
    assert draw(["z"], "traces:failed") is None  # another filter, other rows
    click()
    assert draw(["z"], "traces:failed") is None


def _add_user_page(fake):
    from ui.views.users import _add_user

    return _page(fake, _add_user).run()


def _fill_user(test):
    test.text_input[0].set_value("Uma")
    test.text_input[1].set_value("uma@x.io")
    test.text_input[2].set_value("short")
    return next(b for b in test.button if b.label == "Add user").click().run()


def test_a_mistake_keeps_what_was_typed_and_success_clears_it():
    def refuse(**fields):
        raise ApiError(400, "The password needs at least 10 characters.")

    test = _fill_user(_add_user_page(FakeClient(create_user=refuse)))
    assert "at least 10" in test.error[0].value
    assert [t.value for t in test.text_input] == ["Uma", "uma@x.io", "short"]

    test = _fill_user(_add_user_page(FakeClient(create_user={"id": 2})))
    assert not test.exception, test.exception
    assert [t.value for t in test.text_input] == ["", "", ""]


def test_adding_a_database_leaves_no_password_in_the_form():
    from ui.views.sources import _add_database

    fake = FakeClient(create_source={"id": 2, "name": "my-shop"})
    test = _page(fake, _add_database).run()
    values = {"Name": "My Shop", "Host": "db", "User": "u", "Password": "secret-pw"}
    for field in test.text_input:
        if field.label in values:
            field.set_value(values[field.label])
    next(b for b in test.button if b.label == "Test and add").click().run()

    assert not test.exception, test.exception
    assert fake.count("create_source") == 1
    assert "my-shop" in test.toast[0].value  # as it is kept, not as it was typed
    assert not any(t.value for t in test.text_input if t.label in values)


def test_history_says_who_asked_and_when_nothing_matches():
    from ui.views.history import render

    entry = {
        "id": 1,
        "user_id": 2,
        "source_id": 1,
        "question": "how many",
        "created_at": "2026-12-22T09:50:00Z",
        "status": "success",
        "feedback": None,
    }
    users = [{"id": 2, "name": "", "email": "uma@x.io"}]
    test = _page(FakeClient(sources=[SHOP], history=[entry], users=users), render)
    test.run()
    assert "User" not in test.dataframe[0].value.columns
    test.toggle[0].set_value(True).run()
    assert not test.exception, test.exception
    assert list(test.dataframe[0].value["User"]) == ["uma@x.io"]
    assert "When (UTC)" in test.dataframe[0].value.columns

    test = _page(FakeClient(sources=[SHOP]), render).run()
    assert test.info[0].value == "No questions yet."
    test.selectbox[0].select("shop").run()
    assert test.info[0].value == "No questions match."


def test_every_settings_section_has_a_title():
    from datalyst.config import SECTIONS
    from ui.views.settings import TABS

    assert set(SECTIONS) <= set(TABS)


def test_a_refused_setting_is_named_as_on_the_page():
    from ui.views.settings import _section_form

    def refuse(changes, removed):
        raise ApiError(400, "Invalid settings: auth.token_minutes: enter 9 or less")

    row = {
        "name": "auth.token_minutes",
        "key": "token_minutes",
        "type": "integer",
        "value": 480,
        "default": 480,
        "source": "default",
        "description": "How long a sign-in lasts.",
        "env_var": "X",
        "choices": [],
    }
    fake = FakeClient(update_settings=refuse)
    test = _page(fake, lambda: _section_form("auth", [row])).run()
    test.number_input[0].set_value(1000)
    test.button[0].click().run()

    assert not test.exception, test.exception
    assert test.error[0].value == (
        "Invalid settings: “Sign-in length (minutes)”: enter 9 or less"
    )
    assert test.number_input[0].value == 1000


BIG = 2**64


@pytest.mark.parametrize(
    ("columns", "rows"),
    [
        (["month", "tags", "n"], [["2025-01", ["a"], 1], ["2025-02", ["b"], 2]]),
        (["tags", "n"], [[["a", i], i] for i in range(5)]),
        (["address", "n"], [[{"city": "Pune"}, i] for i in range(5)]),
        (["id", "n"], [[BIG, 1], [BIG + 1, 2]]),
        (["n"], [[BIG]]),
        (["n", ""], [["a", BIG], ["b", -BIG]]),
        (["", ""], [["a", 1], ["b", 2]]),
    ],
)
def test_lists_objects_and_big_numbers_can_be_shown_and_read_aloud(columns, rows):
    from ui.results import show_result
    from ui.speech import spoken_answer

    result = {"columns": columns, "rows": rows, "row_count": len(rows)}
    test = _page(FakeClient(), lambda: show_result(result, "k")).run()
    assert not test.exception, test.exception
    assert spoken_answer({"result": result})


def test_a_chart_that_cannot_be_drawn_leaves_the_table(monkeypatch):
    import plotly.express as px

    from ui.results import show_result

    def broken(*args, **kwargs):
        raise ValueError("no chart")

    monkeypatch.setattr(px, "bar", broken)
    result = {"columns": ["a", "n"], "rows": [["x", 1], ["y", 2]], "row_count": 2}
    test = _page(FakeClient(), lambda: show_result(result, "k")).run()
    assert not test.exception, test.exception
    assert len(test.dataframe) == 1


def test_columns_without_a_name_get_one():
    from ui.charts import unique_names

    assert unique_names(["", " ", "id"]) == ["column", "column (2)", "id"]
