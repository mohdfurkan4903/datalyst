import json

import httpx
import pytest

from ui.charts import ChartSpec, choose_chart
from ui.charts.columns import looks_temporal, numeric_columns
from ui.client import ApiError, DatalystClient
from ui.design import written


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
        (
            ["region", "year", "revenue"],
            [["EU", 2024, 1.0], ["EU", 2025, 2.0], ["US", 2024, 3.0]],
            ChartSpec("line", x="year", y=["revenue"], color="region"),
        ),
        # Two customers called Ann are not one with the sum of both.
        (["name", "total"], [["Ann", 1], ["Ann", 2]], ChartSpec("none")),
        # Six digits can be an amount or a postcode: not a month without a word.
        (["total", "tax"], [[202401, 5], [202402, 6]], ChartSpec("none")),
        (
            ["pin", "orders"],
            [["201301", 5], ["201302", 6]],
            ChartSpec("bar", x="pin", y=["orders"]),
        ),
        (["name", "email"], [["a", "a@x"], ["b", "b@x"]], ChartSpec("none")),
        (["cust_id", "name"], [[1, "a"], [2, "b"]], ChartSpec("none")),
        (["name", "total"], [["a", 1]], ChartSpec("none")),
        ([], [], ChartSpec("none")),
    ],
)
def test_choose_chart(columns, rows, expected):
    assert choose_chart(columns, rows) == expected


def _drawn(columns, rows):
    from ui.charts import draw_chart
    from ui.results.frame import result_frame

    result = {"columns": columns, "rows": rows}
    frame = result_frame(result)
    return draw_chart(frame, choose_chart(list(frame.columns), rows))


def test_years_are_whole_and_in_order():
    figure = _drawn(["year", "revenue"], [[2025, 3.0], [2023, 1.0], [2024, 2.0]])
    assert list(figure.data[0].x) == [2023, 2024, 2025]
    assert list(figure.data[0].y) == [1.0, 2.0, 3.0]
    assert (figure.layout.xaxis.tickformat, figure.layout.xaxis.dtick) == ("d", 1)


def test_months_written_as_a_number_are_months():
    figure = _drawn(["month", "revenue"], [[202401, 3.0], [202312, 1.0]])
    assert list(figure.data[0].x) == ["2023-12", "2024-01"]


@pytest.mark.parametrize(
    ("column", "times", "places"),
    [
        ("day", ["2025-01-02", None, "2025-01-01"], ["2025-01-01", "2025-01-02"]),
        ("month", [202402, None, 202401], ["2024-01", "2024-02"]),
        ("year", [2025, None, 2024], [2024, 2025]),
    ],
)
def test_rows_without_a_date_are_left_out_of_a_line(column, times, places):
    figure = _drawn([column, "orders"], [[time, 5] for time in times])
    assert list(figure.data[0].x) == places


def test_bars_keep_rows_without_a_name_and_do_not_add_measures_up():
    rows = [[None, 1, 2], ["101", 3, 4]]
    figure = _drawn(["shop", "sold", "returned"], rows)
    assert list(figure.data[0].x) == ["(empty)", "101"]
    assert figure.layout.xaxis.type == "category"
    assert figure.layout.barmode == "group"


def test_no_two_lines_look_the_same():
    days = ("2026-01-01", "2026-01-02")
    rows = [[day, f"shop {n}", n] for day in days for n in range(20)]
    lines = _drawn(["day", "shop", "total"], rows).data
    looks = [(line.line.color, line.line.dash) for line in lines]
    assert len(set(looks)) == 20
    assert len({color for color, _ in looks}) == 8
    assert {dash for _, dash in looks[:8]} == {"solid"}


def test_no_two_bars_of_a_group_look_the_same():
    rows = [["north", f"shop {n}", n] for n in range(50)]
    bars = _drawn(["region", "shop", "total"], rows).data
    looks = [(bar.marker.color, bar.marker.pattern.shape) for bar in bars]
    assert len(set(looks)) == 50
    assert len({color for color, _ in looks}) == 8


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
    client.account.login("a@x.io", "pw")
    assert client.sources.all() == [{"id": 1, "name": "shop"}]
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
        make_client(handler).sources.all()
    assert caught.value.unauthorized
    assert caught.value.message == "Sign in first."


def test_raw_error_bodies_are_never_shown():
    def page(request):
        return httpx.Response(
            502, text="<html>Traceback (most recent call last)</html>"
        )

    with pytest.raises(ApiError) as caught:
        make_client(page).sources.all()

    assert caught.value.status == 502
    assert "Traceback" not in caught.value.message


def test_no_content_and_unreachable_server():
    assert make_client(lambda r: httpx.Response(204)).sources.delete(1) is None

    def down(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(ApiError, match="Cannot reach"):
        make_client(down).sources.all()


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
    from ui.views.settings.provider_switch import switch_provider

    problem = switch_provider("llm", _llm(), {"llm.provider": "groq"}, []).problem

    assert "Enter the Groq model" in problem


def test_switching_provider_needs_a_new_key_not_the_old_one():
    from ui.views.settings.provider_switch import switch_provider

    changes = {"llm.provider": "groq", "llm.model": "openai/gpt-oss-20b"}
    problem = switch_provider("llm", _llm(), changes, []).problem
    assert "API key for Groq" in problem

    changes["llm.api_key"] = "new-key"
    switch = switch_provider("llm", _llm(), changes, [])
    assert switch.problem is None
    assert switch.cleared == ["llm.base_url"]
    assert switch.notes == ["The previous provider's server address was cleared."]


def test_switching_to_a_local_server_drops_the_old_key():
    from ui.views.settings.provider_switch import switch_provider

    changes = {"llm.provider": "ollama", "llm.model": "llama3.2"}
    switch = switch_provider("llm", _llm(), changes, [])

    assert switch.problem is None
    assert set(switch.cleared) == {"llm.api_key", "llm.base_url"}


def test_values_pinned_by_environment_are_left_alone():
    from ui.views.settings.provider_switch import switch_provider

    rows = _llm(
        **{
            "llm.model": _setting("llm.model", "gpt-4.1-mini", source="env"),
            "llm.api_key": _setting("llm.api_key", None, source="env", is_set=True),
        }
    )
    switch = switch_provider("llm", rows, {"llm.provider": "groq"}, [])

    assert switch.problem is None
    assert switch.cleared == ["llm.base_url"]


def test_clearing_an_optional_provider_clears_its_model():
    from ui.views.settings.provider_switch import switch_provider

    rows = {
        "describe.provider": _setting("describe.provider", "groq"),
        "describe.model": _setting("describe.model", "openai/gpt-oss-20b"),
        "describe.api_key": _setting("describe.api_key", None, is_set=True),
    }
    switch = switch_provider("describe", rows, {"describe.provider": ""}, [])

    assert switch.problem is None
    assert set(switch.cleared) == {"describe.model", "describe.api_key"}


def test_other_changes_are_not_touched():
    from ui.views.settings.provider_switch import ProviderSwitch, switch_provider

    switch = switch_provider("llm", _llm(), {"llm.temperature": 0.2}, [])
    assert switch == ProviderSwitch(problem=None, cleared=[], notes=[])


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

        from ui.views.ask.read_aloud import read_aloud_switch, reads_aloud

        read_aloud_switch()
        st.session_state["reads"] = reads_aloud()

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
    """Answers every call with an empty list unless told otherwise, and keeps them.
    ``chats__rename`` stands for ``client.chats.rename``."""

    def __init__(self, **answers):
        self.answers = {"account__me": {}, **answers}
        self.calls = []
        for subject, real in vars(DatalystClient("http://api.test")).items():
            setattr(self, subject, FakeSubject(self, subject, real))

    def answer(self, name, args, kwargs):
        self.calls.append((name, args, kwargs))
        answer = self.answers.get(name, [])
        return answer(*args, **kwargs) if callable(answer) else answer

    def count(self, name):
        return sum(1 for call in self.calls if call[0] == name)


class FakeSubject:
    def __init__(self, client, subject, real):
        self._client, self._subject, self._real = client, subject, real

    def __getattr__(self, method):
        getattr(self._real, method)  # an error if the real client doesn't have it
        name = f"{self._subject}__{method}"
        return lambda *args, **kwargs: self._client.answer(name, args, kwargs)


SHOP = {"id": 1, "name": "shop", "kind": "postgresql", "status": "ready"}
STOCK = {"id": 2, "name": "stock", "kind": "postgresql", "status": "ready"}


def _entry(id: int, question: str, source: int = 1, **more) -> dict:
    return {
        "id": id,
        "source_id": source,
        "question": question,
        "status": "success",
        "sql": "select 1",
        "row_count": 1,
        "feedback": None,
        **more,
    }


ONE = {"columns": ["n"], "rows": [[3]], "row_count": 1}


def _chats(**answers) -> FakeClient:
    """Two saved chats, each about its own source, and one about a source that
    this user can no longer use."""
    chats = {
        7: {"id": 7, "source_id": 1, "title": "Sales *2025*"},
        8: {"id": 8, "source_id": 2, "title": "Stock"},
        9: {"id": 9, "source_id": 3, "title": "Secret"},
    }

    def conversation(chat_id):
        chat = chats[chat_id]
        entry = _entry(chat_id * 10, f"asked in {chat_id}", chat["source_id"])
        return {"conversation": chat, "entries": [entry]}

    return FakeClient(
        **{
            "sources__all": [SHOP, STOCK],
            "account__me": {},
            "chats__all": list(chats.values()),
            "chats__open": conversation,
            "questions__ask": {"id": 5, "conversation_id": 7, "result": ONE},
            "questions__run_sql": ONE,
            **answers,
        }
    )


def _ask_page(fake, picked="shop"):
    """The chat page of someone who picked this source before; None for nobody."""
    from ui.views.ask import render

    test = _page(fake, render)
    if picked:
        test.session_state["active_source"] = picked
    return test.run()


def _said(test) -> list[str]:
    assert not test.exception, test.exception
    return [m.markdown[0].value for m in test.chat_message if m.markdown]


def test_the_sidebar_lists_the_chats_of_every_source_that_can_be_used():
    test = _ask_page(_chats())
    labels = [b.label for b in test.sidebar.button]
    assert labels == ["New chat", "Sales \\*2025\\*", "Stock"]
    assert test.title[0].value == "What do you want to know?"


def test_opening_a_chat_also_picks_its_source():
    fake = _chats()
    test = _ask_page(fake)
    test.button(key="open-8").click().run()
    assert _said(test) == ["asked in 8"]
    assert test.selectbox[0].value == "stock"

    test.chat_input[0].set_value("and now?").run()
    assert not test.exception, test.exception
    asked = next(c for c in fake.calls if c[0] == "questions__ask")
    assert asked[1] == (2, "and now?", 8)


def test_a_new_chat_starts_empty_and_on_the_source_that_was_picked_last():
    test = _ask_page(_chats())
    test.selectbox[0].select("stock").run()
    test.button(key="open-7").click().run()
    assert test.selectbox[0].value == "shop"
    test.sidebar.button[0].click().run()
    assert _said(test) == [] and test.title
    assert test.selectbox[0].value == "stock"  # opening a chat picks nothing


def test_each_chat_has_its_own_source_picker():
    """One picker for all would carry the last chat's source into the next, which
    then looks like a choice of another source and closes the chat."""
    test = _ask_page(_chats())
    keys = [test.selectbox[0].key]
    for chat in (8, 7):
        test.button(key=f"open-{chat}").click().run()
        keys.append(test.selectbox[0].key)
    assert len(set(keys)) == 3
    assert _said(test) == ["asked in 7"]


def test_picking_another_source_in_a_chat_starts_another_chat():
    fake = _chats()
    test = _ask_page(fake)
    test.button(key="open-8").click().run()
    test.selectbox[0].select("shop").run()
    assert _said(test) == [] and test.title
    test.chat_input[0].set_value("hi").run()
    asked = next(c for c in fake.calls if c[0] == "questions__ask")
    assert asked[1] == (1, "hi", None)


def _name_box(test):
    [box] = [t for t in test.text_input if t.label == "Chat name"]
    return box


def _rename(test, name):
    _name_box(test).set_value(name)
    [save] = [b for b in test.button if b.label == "Rename"]
    return save.click().run()


def test_a_chat_can_be_renamed():
    chats = [{"id": 8, "source_id": 2, "title": "Stock"}]
    fake = _chats(
        chats__all=lambda limit: chats,
        chats__rename=lambda i, title: chats[0].update(title=title),
    )
    test = _ask_page(fake)
    test.button(key="open-8").click().run()
    [box] = [t for t in test.text_input if t.label == "Chat name"]
    assert box.value == "Stock" and not box.max_chars

    _rename(test, "Stock *now*")

    assert not test.exception, test.exception
    assert test.button(key="open-8").label == r"Stock \*now\*"
    assert _said(test), "the chat stays open"


def test_the_name_is_there_when_the_menu_is_opened_later():
    """The browser only draws the menu when it is opened, and then shows what the
    page said last."""
    test = _ask_page(_chats())
    test.button(key="open-8").click().run()
    first = _name_box(test).proto.default
    assert first and _name_box(test.run()).proto.default == first


def test_a_name_the_server_refuses_stays_in_the_box():
    def refuse(*_):
        raise ApiError(400, "Give the chat a name.")

    test = _ask_page(_chats(chats__rename=refuse))
    test.button(key="open-8").click().run()
    _rename(test, "  ")
    assert [e.value for e in test.error] == [r"Give the chat a name\."]
    assert next(t for t in test.text_input if t.label == "Chat name").value == "  "


def test_renaming_a_chat_deleted_in_another_window_says_so():
    chats = [{"id": 8, "source_id": 2, "title": "Stock"}]

    def gone(*_):
        raise ApiError(404, "Chat 8 does not exist.")

    fake = _chats(chats__all=lambda limit: chats, chats__rename=gone)
    test = _ask_page(fake)
    test.button(key="open-8").click().run()
    box = next(t for t in test.text_input if t.label == "Chat name").key
    chats.clear()
    _rename(test, "Shelves")
    assert [e.value for e in test.error] == [r"Chat 8 does not exist\."]
    # The same box as before: a new one would be in a closed menu.
    assert test.text_input(key=box).value == "Shelves"


def test_a_deleted_chat_is_closed():
    fake = _chats()
    test = _ask_page(fake)
    test.button(key="open-8").click().run()
    test.button(key="delete-chat-8").click().run()
    assert _said(test) == [] and fake.count("chats__delete") == 1


def test_an_answer_seen_in_this_session_is_still_there_when_its_chat_is_reopened():
    fake = _chats(
        chats__open=lambda i: {
            "conversation": {"id": i, "source_id": 1},
            "entries": [_entry(5, "how many"), _entry(6, "older")],
        }
    )
    test = _ask_page(fake)
    test.chat_input[0].set_value("how many").run()
    test.button(key="open-7").click().run()
    assert not test.exception, test.exception
    assert [m.value for m in test.metric] == ["3"]  # no query was run again
    assert fake.count("questions__run_sql") == 0
    test.button(key="rerun-6").click().run()
    assert len(test.metric) == 2 and fake.count("questions__run_sql") == 1


def test_a_question_is_shown_as_it_was_typed():
    """Two prices in Markdown are a formula, and a # is a title."""
    test = _ask_page(_chats())
    question = "# orders between $5 and $10\nfor *vip* customers"
    test.chat_input[0].set_value(question).run()
    shown = _said(test)[0]
    assert shown == ("\\# orders between \\$5 and \\$10  \nfor \\*vip\\* customers")


@pytest.mark.parametrize(
    ("error", "shown", "hidden"),
    [
        ('near "(": syntax error', "Try asking it another way", None),
        (
            "Interrupted: it ran longer than the maximum execution time.",
            "Try a narrower question",
            "Interrupted",
        ),
        (
            "The query ran longer than 30 seconds and was stopped.",
            "Try a narrower question",
            None,
        ),
        ("The AI model could not answer this question.", "AI model", "another way"),
    ],
)
def test_a_failed_answer_says_what_to_do(error, shown, hidden):
    test = _ask_page(_chats(questions__ask={"id": 5, "error": error}))
    test.chat_input[0].set_value("how many").run()
    assert not test.exception, test.exception
    assert shown in test.error[0].value
    assert hidden is None or hidden not in test.error[0].value


def test_the_open_chat_is_still_open_after_visiting_another_page():
    from streamlit.testing.v1 import AppTest

    def app(fake):
        import streamlit as st

        from ui.views.ask import render

        st.session_state.client = fake
        if not st.session_state.get("elsewhere"):
            render()

    test = AppTest.from_function(app, kwargs={"fake": _chats()}).run()
    test.button(key="open-8").click().run()
    for elsewhere in (True, False):
        test.session_state["elsewhere"] = elsewhere
        test.run()
    assert _said(test) == ["asked in 8"]
    assert test.selectbox[0].value == "stock"


def test_feedback_is_saved_and_shown():
    fake = _chats(questions__feedback=None)
    test = _ask_page(fake)
    test.chat_input[0].set_value("how many").run()
    up = next(b for b in test.button if b.key.startswith("feedback-1-"))
    up.click().run()
    assert not test.exception, test.exception
    assert next(c for c in fake.calls if c[0] == "questions__feedback")[1] == (5, 1)
    up = next(b for b in test.button if b.key.startswith("feedback-1-"))
    assert "your feedback" in up.help


def test_an_answer_with_a_chart_is_also_said_in_words():
    rows = [[f"2025-0{m}", n] for m, n in ((1, 310), (2, 342), (3, 298), (4, 371))]
    result = {"columns": ["month", "orders"], "rows": rows, "row_count": 4}
    test = _ask_page(_chats(questions__ask={"id": 5, "result": result}))
    test.chat_input[0].set_value("orders by month").run()
    assert not test.exception, test.exception
    assert "The highest is April 2025, with 371" in test.text[0].value
    assert "screen" not in test.text[0].value


def test_only_admins_see_other_peoples_sources_to_manage():
    from ui.views.sources import render

    mine = {"id": 3, "name": "mine", "kind": "files", "status": "ready", "owner_id": 2}
    other = {**mine, "id": 4, "name": "other", "owner_id": 9}

    def as_user():
        import streamlit as st

        st.session_state.admin = False
        st.session_state.user = {"id": 2, "email": "u@x.io", "role": "analyst"}
        render()

    fake = FakeClient(sources__all=[SHOP, mine, other])
    test = _page(fake, as_user).run()
    assert not test.exception, test.exception
    assert [b.key for b in test.button if b.label == "Manage"] == ["manage-3"]
    assert fake.count("users__all") == 0  # only admins may ask for them

    test = _page(fake, render).run()
    keys = [b.key for b in test.button if b.label == "Manage"]
    assert keys == ["manage-1", "manage-3", "manage-4"]


def test_activity_shows_one_view_at_a_time():
    from ui.views.activity import render

    fake = FakeClient()
    test = _page(fake, render).run()
    assert not test.exception, test.exception
    assert fake.count("questions__history") == 1 and not fake.count("activity__traces")
    assert not fake.count("activity__logs")


@pytest.mark.parametrize("voice", [False, True])
def test_a_question_can_be_asked_with_and_without_voice(voice):
    from ui.views.ask import render

    fake = FakeClient(
        sources__all=[SHOP],
        account__me={"voice": voice},
        questions__ask={
            "id": 5,
            "result": {"columns": ["n"], "rows": [[3]], "row_count": 1},
        },
    )
    test = _page(fake, render).run()
    test.chat_input[0].set_value("how many orders").run()

    assert not test.exception, test.exception
    assert fake.count("questions__ask") == 1
    assert test.metric[0].value == "3"


def test_columns_with_the_same_name_can_be_shown_and_read_aloud():
    from ui.result_data import unique_names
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
        ("files", "Add file", "files__add"),
        ("sqlite-upload", "Replace", "files__replace_database"),
    ],
)
def test_a_file_is_sent_once_and_only_when_asked(monkeypatch, kind, button, sent):
    import streamlit as st

    from ui.views.sources import upload_panel

    # The browser keeps the chosen file, so every redraw sees it again.
    monkeypatch.setattr(st, "file_uploader", lambda *a, **k: _Upload())
    fake = FakeClient(
        account__me={},
        files__database=None,
        **{
            sent: [{"table": "a", "notes": [], "replaced": False}]
            if kind == "files"
            else {"ok": True}
        },
        files__all=[],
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
    from ui.views.users import add_person

    return _page(fake, add_person).run()


def _fill_user(test):
    test.text_input[0].set_value("Uma")
    test.text_input[1].set_value("uma@x.io")
    test.text_input[2].set_value("short")
    return next(b for b in test.button if b.label == "Add person").click().run()


def test_a_mistake_keeps_what_was_typed_and_success_clears_it():
    def refuse(**fields):
        raise ApiError(400, "The password needs at least 10 characters.")

    test = _fill_user(_add_user_page(FakeClient(users__create=refuse)))
    assert "at least 10" in test.error[0].value
    assert [t.value for t in test.text_input] == ["Uma", "uma@x.io", "short"]

    test = _fill_user(_add_user_page(FakeClient(users__create={"id": 2})))
    assert not test.exception, test.exception
    assert [t.value for t in test.text_input] == ["", "", ""]


def test_adding_a_database_leaves_no_password_in_the_form():
    from ui.views.sources.add_database import add_database_form

    fake = FakeClient(sources__create={"id": 2, "name": "my-shop", "open_to_all": True})
    test = _page(fake, add_database_form).run()
    values = {"Name": "My Shop", "Host": "db", "User": "u", "Password": "secret-pw"}
    for field in test.text_input:
        if field.label in values:
            field.set_value(values[field.label])
    next(b for b in test.button if b.label == "Test and add").click().run()

    assert not test.exception, test.exception
    assert fake.count("sources__create") == 1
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
    test = _page(
        FakeClient(sources__all=[SHOP], questions__history=[entry], users__all=users),
        render,
    )
    test.run()
    assert "Person" not in test.dataframe[0].value.columns
    test.toggle[0].set_value(True).run()
    assert not test.exception, test.exception
    assert list(test.dataframe[0].value["Person"]) == ["uma@x.io"]
    assert "When" in test.dataframe[0].value.columns

    test = _page(FakeClient(sources__all=[SHOP]), render).run()
    assert test.caption[0].value == "No questions yet."
    test.selectbox[0].select("shop").run()
    assert test.caption[0].value == "No questions match."


def test_every_settings_section_has_a_title():
    from datalyst.config import SECTIONS
    from ui.views.settings.texts import TITLES

    assert set(SECTIONS) <= set(TITLES)


def test_every_setting_has_a_plain_name():
    from datalyst.config import OPTIONS
    from ui.views.settings.providers import PROVIDERS, SPEAKERS
    from ui.views.settings.texts import ADVANCED_SECTIONS, LABELS, MAIN_SECTIONS

    unnamed = [o.name for o in OPTIONS if not {o.name, o.key} & set(LABELS)]
    assert unnamed == []
    assert {c for o in OPTIONS for c in o.choices} <= {*PROVIDERS, *SPEAKERS}
    shown = {
        *MAIN_SECTIONS,
        *(name for names in ADVANCED_SECTIONS.values() for name in names),
    }
    assert {o.section for o in OPTIONS} == shown  # no section left out


@pytest.mark.parametrize(
    ("provider", "shown", "more"),
    [
        ("openai", ["model", "api_key"], ["base_url"]),
        ("ollama", ["model", "base_url"], ["api_key"]),
        (None, [], ["model", "api_key", "base_url"]),
    ],
)
def test_only_the_fields_a_provider_needs_are_shown_first(provider, shown, more):
    from ui.views.settings.fields import arrange

    keys = ("provider", "model", "api_key", "base_url")
    options = [{"name": f"voice.{key}", "key": key} for key in keys]
    first, rest = arrange("voice", options, provider)
    assert [o["key"] for o in first] == shown
    assert [o["key"] for o in rest] == more


def _model_options(provider="ollama"):
    from datalyst.config import OPTIONS

    values = {"provider": provider, "model": "m", "base_url": "http://x"}
    return [
        {
            "name": o.name,
            "key": o.key,
            "section": o.section,
            "section_title": "",
            "type": o.type.value,
            "value": values.get(o.key, None if o.secret else o.default),
            "default": o.default,
            "source": "metastore",
            "is_set": False,
            "description": o.description,
            "env_var": o.env_var,
            "choices": list(o.choices),
        }
        for o in OPTIONS
        if o.section == "llm"
    ]


def test_saving_the_model_also_checks_that_it_works():
    from ui.views.settings.section import show_section

    works = {"ok": True, "detail": "m answered", "duration_ms": 5}
    fake = FakeClient(settings__test=works, settings__update=[])
    options = _model_options()
    test = _page(fake, lambda: show_section("llm", options)).run()
    assert not test.exception, test.exception
    assert fake.count("settings__test") == 0

    next(t for t in test.text_input if t.label == "Model").set_value("other")
    next(b for b in test.button if b.label == "Save and test").click().run()
    assert not test.exception, test.exception
    assert fake.count("settings__update") == fake.count("settings__test") == 1
    assert "It works" in test.success[-1].value
    test.run()
    assert fake.count("settings__test") == 1  # once for each click

    next(b for b in test.button if b.label == "Save and test").click().run()
    assert fake.count("settings__test") == 2  # also when nothing was changed


def test_defaults_are_restored_only_after_a_question():
    from ui.views.settings.section import show_section

    fake = FakeClient(settings__update=[])
    options = _model_options()
    test = _page(fake, lambda: show_section("llm", options)).run()

    def click(label):
        next(b for b in test.button if b.label == label).click().run()
        assert not test.exception, test.exception

    click("Restore defaults")
    assert "Model" in test.warning[0].value
    click("Keep")
    assert not test.warning and fake.count("settings__update") == 0
    click("Restore defaults")
    click("Remove and restore")
    [(_, (changes, removed), _)] = [c for c in fake.calls if c[0] == "settings__update"]
    assert changes == {} and "llm.model" in removed
    assert not test.warning


def test_saving_one_option_keeps_what_another_admin_changed_in_the_next():
    from ui.views.settings.section import show_section

    fake = FakeClient(settings__update=[])
    options = _model_options()
    tokens = next(o for o in options if o["name"] == "llm.max_retries")
    test = _page(fake, lambda: show_section("llm", options)).run()
    tokens["value"] = tokens["value"] + 100  # saved by someone else
    next(t for t in test.text_input if t.label == "Model").set_value("other")
    next(b for b in test.button if b.label == "Save and test").click().run()
    assert not test.exception, test.exception
    [(_, (changes, _), _)] = [c for c in fake.calls if c[0] == "settings__update"]
    assert list(changes) == ["llm.model"]


@pytest.mark.parametrize(("provider", "ready"), [("ollama", True), ("openai", False)])
def test_a_first_time_admin_is_shown_the_two_steps(provider, ready):
    from ui.views.settings import model_ready

    assert model_ready(_model_options(provider)) is ready
    test = _ask_page(FakeClient(account__me={}, settings__all=_model_options(provider)))
    assert not test.exception, test.exception
    assert any("Two steps" in m.value for m in test.markdown)


def test_people_are_listed_and_managed_one_at_a_time():
    from ui.views.users import render

    me = {
        "id": 1,
        "name": "Asha",
        "email": "a@x.io",
        "role": "admin",
        "active": True,
        "last_login_at": None,
    }
    uma = {**me, "id": 2, "name": "", "email": "u@x.io", "role": "analyst"}
    fake = FakeClient(users__all=[me, uma], users__update={"id": 2})
    test = _page(fake, render).run()
    test.button(key="manage-person-1").click().run()
    assert not test.exception, test.exception
    assert "Block" not in [b.label for b in test.button]  # not your own account

    test.button[0].click().run()  # back to the list
    test.button(key="manage-person-2").click().run()
    next(b for b in test.button if b.label == "Block").click().run()
    assert not test.exception, test.exception
    assert fake.count("users__update") == 1


def test_a_name_and_an_email_can_be_corrected():
    from ui.views.users import render

    uma = {
        "id": 2,
        "name": "Uma",
        "email": "u@x.io",
        "role": "analyst",
        "active": True,
        "last_login_at": None,
    }
    fake = FakeClient(users__all=[uma], users__update=uma)
    test = _page(fake, render).run()
    test.button(key="manage-person-2").click().run()

    def save():
        next(b for b in test.button if b.label == "Save").click().run()
        assert not test.exception, test.exception

    save()
    assert fake.count("users__update") == 0  # nothing was changed
    test.text_input[1].set_value(" uma@x.io ")
    save()
    [asked] = [c for c in fake.calls if c[0] == "users__update"]
    assert asked[2] == {"email": "uma@x.io"}


@pytest.mark.parametrize("admin", [True, False])
def test_saved_examples_are_listed_and_deleted_by_admins_only(admin):
    def body():
        import streamlit as st

        from ui.views.catalog.examples import show_examples

        st.session_state.admin = admin
        show_examples({"id": 1})

    example = {"id": 5, "question": "How many?", "sql": "SELECT 1", "created_by": None}
    fake = FakeClient(questions__examples=[example], questions__delete_example=None)
    test = _page(fake, body).run()
    assert not test.exception, test.exception
    assert test.code[0].value == "SELECT 1"
    assert bool(test.button) is admin
    if admin:
        test.button(key="delete-example-5").click().run()
        assert fake.count("questions__delete_example") == 1


def test_removing_someone_names_all_the_data_that_goes_with_them():
    from datalyst.connectors import UPLOAD_KINDS

    def body():
        from ui.views.users.remove_person import remove_person

        remove_person(2)

    source = {"owner_id": 2, "open_to_all": False}
    sources = [{**source, "name": f"my-{kind}", "kind": kind} for kind in UPLOAD_KINDS]
    test = _page(FakeClient(sources__all=sources), body).run()
    assert not test.exception, test.exception
    for kind in UPLOAD_KINDS:
        assert f"my-{kind}" in test.warning[0].value.replace("\\", "")


def test_a_password_is_kept_when_the_tab_key_leaves_its_field():
    """Streamlit forgets it, unless it is told to keep what is typed at once."""
    from ui.views.sources.add_database import add_database_form

    test = _page(FakeClient(), add_database_form).run()
    [password] = [t for t in test.text_input if t.label == "Password"]
    assert password.proto.live_debounce_ms > 0


def test_the_list_of_traces_names_each_kind_in_the_plural():
    from ui.views.traces import render

    test = _page(FakeClient(), render).run()
    assert test.selectbox[0].options[:3] == ["Everything", "Questions", "Queries"]


def test_words_for_counts_sizes_and_times():
    from datetime import UTC, datetime, timedelta

    from ui.design import ago, count, file_size

    assert [count(n, "row") for n in (0, 1, 1200)] == ["0 rows", "1 row", "1,200 rows"]
    assert [file_size(n) for n in (10, 2048, 5 * 1024**2)] == ["1 KB", "2 KB", "5.0 MB"]
    now = datetime.now(UTC)
    assert ago(None) == "never" and ago(now.isoformat()) == "just now"
    assert ago((now - timedelta(minutes=5)).isoformat()) == "5 minutes ago"
    assert ago((now - timedelta(hours=1, minutes=2)).isoformat()) == "1 hour ago"
    assert ago("2025-03-04T10:00:00Z") == "4 Mar 2025"


def test_times_in_a_table_are_readable():
    import pandas as pd

    from ui.results.times import readable_times

    frame = pd.DataFrame(
        {
            "at": ["2026-04-01T21:08:46.947741+00:00", None],
            "local": ["2026-04-01T21:08:46+05:30", "2026-04-01T21:08:46"],
            "day": ["2026-04-01T00:00:00", "2026-04-02 00:00:00"],
            "mixed": ["2026-04-01T21:08:46", "soon"],
            "n": [1, 2],
        }
    )
    shown = readable_times(frame)
    assert shown["at"][0] == "2026-04-01 21:08:46 UTC" and pd.isna(shown["at"][1])
    assert list(shown["local"]) == ["2026-04-01 21:08:46 +05:30", "2026-04-01 21:08:46"]
    assert list(shown["day"]) == ["2026-04-01", "2026-04-02"]
    assert list(shown["mixed"]) == list(frame["mixed"])
    assert list(shown["n"]) == [1, 2]


def test_people_are_asked_for_only_when_access_is_limited():
    from ui.views.sources.access import show_access

    uma = {"id": 2, "name": "Uma", "email": "u@x.io", "role": "analyst"}
    access = {"open_to_all": True, "user_ids": [], "group_ids": []}
    fake = FakeClient(
        sources__access=access, users__all=[uma], sources__set_access={"ok": 1}
    )
    test = _page(fake, lambda: show_access(SHOP)).run()
    assert not test.multiselect and not test.button

    test.radio[0].set_value(False).run()
    test.multiselect[0].select("Uma (u@x.io)").run()
    test.button[0].click().run()
    assert not test.exception, test.exception
    saved = next(c for c in fake.calls if c[0] == "sources__set_access")
    assert saved[1][:4] == (1, False, [2], [])


def test_an_admin_on_the_access_list_stays_on_it():
    from ui.views.sources.access import show_access

    uma = {"id": 2, "name": "Uma", "email": "u@x.io", "role": "analyst"}
    ada = {"id": 3, "name": "Ada", "email": "a@x.io", "role": "admin"}
    fake = FakeClient(
        sources__access={"open_to_all": False, "user_ids": [3], "group_ids": []},
        users__all=[uma, ada],
        sources__set_access={"ok": 1},
    )
    test = _page(fake, lambda: show_access(SHOP)).run()
    test.multiselect[0].select("Uma (u@x.io)").run()
    test.button[0].click().run()
    saved = next(c for c in fake.calls if c[0] == "sources__set_access")
    assert saved[1][:4] == (1, False, [2, 3], [])


@pytest.mark.parametrize(
    ("owner_id", "hint"),
    [
        (2, "Uma added this and can always use it."),
        (3, "With nobody chosen, only admins can use it."),  # Ada, an admin
        (None, "With nobody chosen, only admins can use it."),
    ],
)
def test_the_owner_is_not_someone_to_choose(owner_id, hint):
    from ui.views.sources.access import show_access

    uma = {"id": 2, "name": "Uma", "email": "u@x.io", "role": "analyst"}
    ada = {"id": 3, "name": "Ada", "email": "a@x.io", "role": "admin"}
    bob = {"id": 4, "name": "Bob", "email": "b@x.io", "role": "analyst"}
    listed = [owner_id] if owner_id else []
    fake = FakeClient(
        sources__access={"open_to_all": False, "user_ids": listed, "group_ids": []},
        users__all=[uma, ada, bob],
        sources__set_access={"ok": 1},
    )
    source = {**SHOP, "owner_id": owner_id}
    test = _page(fake, lambda: show_access(source)).run()
    assert not test.exception, test.exception
    assert not test.button  # nothing to save yet
    assert ("Uma (u@x.io)" in test.multiselect[0].options) is (owner_id != 2)
    assert hint in [caption.value for caption in test.caption]

    test.multiselect[0].select("Bob (b@x.io)").run()
    test.button[0].click().run()
    saved = next(c for c in fake.calls if c[0] == "sources__set_access")
    assert saved[1][:4] == (1, False, [4, *listed], [])


def test_the_app_has_no_emojis():
    import re
    from pathlib import Path

    emoji = re.compile("[\U0001f300-\U0001faff\u2600-\u27bf\u26aa\u2b00-\u2bff]")
    pages = Path(__file__).parents[2].joinpath("ui").rglob("*.py")
    assert [p.name for p in pages if emoji.search(p.read_text())] == []


def test_a_refused_setting_is_named_as_on_the_page():
    from ui.views.settings.section import section_form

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
    fake = FakeClient(settings__update=refuse)
    test = _page(fake, lambda: section_form("auth", [row])).run()
    test.number_input[0].set_value(1000)
    test.button[0].click().run()

    assert not test.exception, test.exception
    assert test.error[0].value.replace("\\", "") == (
        "Invalid settings: “Stay signed in for (minutes)”: enter 9 or less"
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
    from ui.result_data import unique_names

    assert unique_names(["", " ", "id"]) == ["column", "column (2)", "id"]


def _down(*args, **kwargs):
    raise ApiError(0, "Cannot reach the Datalyst server.")


def test_a_page_that_cannot_load_does_not_look_empty():
    from ui.views.sources import render

    fake = FakeClient(sources__all=_down)
    test = _page(fake, render).run()
    assert [e.value for e in test.error] == [
        written("Cannot reach the Datalyst server.")
    ]
    assert not [m for m in test.markdown if "Add your first" in m.value]
    fake.answers["sources__all"] = [SHOP]
    test.button(key="try-again").click().run()
    assert not test.error and not test.exception


def test_a_chat_and_its_question_survive_an_outage():
    fake = _chats()
    test = _ask_page(fake)
    test.button(key="open-7").click().run()
    for name in ("sources__all", "chats__all", "questions__ask", "account__me"):
        fake.answers[name] = _down
    test.chat_input[0].set_value("how many?").run()
    assert _said(test)[0] == "asked in 7" and "how many?" in _said(test)
    assert written("Cannot reach the Datalyst server.") in [e.value for e in test.error]


def test_a_refused_file_leaves_the_question_typed_with_it():
    def refuse(files):
        raise ApiError(400, "It may be damaged.")

    fake = _chats(files__attach=refuse)
    test = _ask_page(fake)
    test.session_state["pending"] = {
        "text": "what is the total?",
        "files": [("broken.xlsx", b"x")],
        "said": None,
    }
    test.run()
    assert "what is the total?" in _said(test)
    assert [e.value for e in test.error] == [written("It may be damaged.")]


def test_good_files_are_shown_when_another_cannot_be_read():
    table = {"table": "sales", "columns": ["a"], "rows": 1, "replaced": False}
    added = {"source": {"id": 2}, "tables": [table], "problems": ["bad.xlsx: no."]}
    fake = _chats(files__attach=added)
    test = _ask_page(fake)
    test.session_state["pending"] = {
        "text": "what is the total?",
        "files": [("sales.csv", b"a"), ("bad.xlsx", b"x")],
        "said": None,
    }
    test.run()
    assert not test.exception, test.exception
    assert any("sales" in m.value for m in test.markdown)
    assert "what is the total?" in _said(test)
    [error] = [e.value for e in test.error]
    assert "bad" in error and "not asked yet" in error
    assert fake.count("questions__ask") == 0


def test_a_file_of_another_type_gets_a_message(monkeypatch):
    from types import SimpleNamespace

    import streamlit as st

    from ui.views.ask import question_box

    warned = []
    nothing = SimpleNamespace(text="", files=[], audio=None)
    monkeypatch.setattr(question_box, "voice_ready", lambda: False)
    monkeypatch.setattr(question_box, "upload_limit_mb", lambda: 200)
    monkeypatch.setattr(question_box, "current_chat", lambda: {"can_attach": True})
    monkeypatch.setattr(st, "chat_input", lambda *args, **kwargs: nothing)
    monkeypatch.setattr(st, "warning", warned.append)
    assert question_box.question_box() is None
    assert "can't be read here" in warned[0]


def test_a_stored_upload_limit_that_is_too_large_is_cut(monkeypatch):
    from ui.session import features

    limits = {"limits": {"max_upload_mb": 10**12}}
    monkeypatch.setattr(features, "_features", lambda: limits)
    assert features.upload_limit_mb() == 2**31 - 1


@pytest.mark.parametrize(("status", "ended"), [(401, True), (0, False), (503, False)])
def test_only_the_server_can_end_a_sign_in(monkeypatch, status, ended):
    from types import SimpleNamespace

    import streamlit as st

    from ui.session import SESSION_COOKIE, restore_session, signing_in

    def me():
        raise ApiError(status, "no")

    fake = FakeClient(account__me=me)
    state = SimpleNamespace(cookie=None)
    state.get = lambda name, default=None: getattr(state, name, default)
    context = SimpleNamespace(cookies={SESSION_COOKIE: "a.b.c"})
    monkeypatch.setattr(st, "session_state", state)
    monkeypatch.setattr(st, "context", context)
    monkeypatch.setattr(signing_in, "client", lambda: fake)
    if ended:
        restore_session()
    else:
        with pytest.raises(ApiError):
            restore_session()
    assert (state.cookie == ("", 0)) is ended
    tokens = [args[0] for name, args, _ in fake.calls if name == "account__use_token"]
    assert tokens == ["a.b.c", None]


def test_a_proxys_page_is_not_taken_for_an_answer():
    client = make_client(lambda request: httpx.Response(200, text="<html>hello"))
    with pytest.raises(ApiError) as refused:
        client.sources.all()
    assert "html" not in refused.value.message


def test_switching_provider_says_when_the_model_is_missing():
    from ui.views.settings.provider_switch import switch_provider

    changes = {"llm.provider": "groq", "llm.model": ""}
    problem = switch_provider("llm", _llm(), changes, []).problem
    assert problem == "Enter the Groq model to use."


@pytest.mark.parametrize("role", ["admin", "analyst"])
def test_deleting_a_source_says_what_else_is_deleted(role):
    def body():
        import streamlit as st

        from ui.views.sources.manage_source import manage_as_admin, manage_as_owner

        source = {
            "id": 1,
            "name": "sales",
            "kind": "files",
            "status": "ready",
            "llm_data_policy": "rows",
            "open_to_all": True,
        }
        is_admin = st.session_state.get("role") == "admin"
        (manage_as_admin if is_admin else manage_as_owner)(source)

    fake = FakeClient(
        account__me={},
        sources__status={"workers": [1]},
        sources__access={"open_to_all": True, "user_ids": [], "group_ids": []},
    )
    test = _page(fake, body)
    test.session_state["role"] = role
    test.run()
    assert not test.exception, test.exception
    [warning] = [
        m.value
        for m in test.markdown
        if "from Datalyst?" in m.value or "Datalyst learned" in m.value
    ]
    assert "Everyone's chats, questions and memories about it" in warning
