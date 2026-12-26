"""Answers in plain English, from the switch to the chat: who gets a text, and when
the rows of an answer reach the AI model."""

import json

import pytest

from datalyst.agent.wording.prompt import WORDING_PROMPT
from datalyst.bootstrap import build_service
from tests.integration.test_mcp import call, new_token
from tests.unit.fakes import RecordingLLM, sql_reply

pytestmark = pytest.mark.integration

QUESTION = "How many orders per status?"
QUERY = "SELECT status, count(*) AS orders FROM orders GROUP BY status"
TEXT = "Most orders are shipped."
SWITCH = "answers.in_words"


class Model(RecordingLLM):
    """Writes queries, and puts rows in words when it gets any."""

    def __init__(self):
        super().__init__()
        self.text = TEXT
        self.asked_for_words: list[str] = []

    def invoke(self, messages):
        is_wording = messages[0].content == WORDING_PROMPT
        if is_wording:
            self.asked_for_words.append(messages[-1].content)
        reply = self.text if is_wording else sql_reply(QUERY)
        if isinstance(reply, Exception):
            raise reply
        self._replies = [getattr(reply, "content", reply)]
        return super().invoke(messages)


@pytest.fixture
def model(api, metastore, config, monkeypatch):
    """Behind the real wiring, which decides who gets a text."""
    llm = Model()
    registry = api.app.state.services.registry
    registry._factory = lambda source: build_service(
        config.current(), metastore, source
    )
    monkeypatch.setattr("datalyst.bootstrap.analyst.create_chat_model", lambda _: llm)
    return llm


def _switch(api, admin, is_on):
    changed = api.put(
        "/api/settings", headers=admin, json={"values": {SWITCH: is_on}, "reset": []}
    )
    assert changed.status_code == 200, changed.text


def _ask(api, who, shop, **more):
    asked = {"question": QUESTION, **more}
    reply = api.post(f"/api/sources/{shop}/ask", headers=who, json=asked)
    assert reply.status_code == 200, reply.text
    return reply.json()


def test_an_answer_has_a_text_that_stays_in_the_chat(api, analyst, shop, model):
    answer = _ask(api, analyst, shop)
    assert answer["text"] == TEXT
    assert answer["result"]["row_count"] > 1
    [request] = model.asked_for_words
    assert QUESTION in request and '"shipped"' in request

    chat = api.get(
        f"/api/conversations/{answer['conversation_id']}", headers=analyst
    ).json()
    assert [entry["text"] for entry in chat["entries"]] == [TEXT]
    anywhere = api.post("/api/ask", headers=analyst, json={"question": QUESTION})
    assert anywhere.json()["answer"]["text"] == TEXT


def test_turned_off_no_rows_are_sent(api, admin, analyst, shop, model):
    _switch(api, admin, False)
    answer = _ask(api, analyst, shop)
    assert answer["text"] is None and answer["result"]["rows"]
    assert model.asked_for_words == []
    assert "shipped" not in model.prompts[-1].split("Question")[-1]

    _switch(api, admin, True)
    assert _ask(api, analyst, shop)["text"] == TEXT


@pytest.mark.parametrize("policy", ["stats", "names"])
def test_the_privacy_of_a_source_comes_first(api, admin, analyst, shop, model, policy):
    changed = api.patch(
        f"/api/sources/{shop}", headers=admin, json={"llm_data_policy": policy}
    )
    assert changed.status_code == 200, changed.text
    assert _ask(api, analyst, shop)["text"] is None
    assert model.asked_for_words == []


@pytest.mark.parametrize(
    "text", [RuntimeError("away"), "", "There are 987,654 orders."]
)
def test_without_a_good_text_the_answer_is_still_there(api, analyst, shop, model, text):
    model.text = text
    answer = _ask(api, analyst, shop)
    assert answer["text"] is None and answer["error"] is None
    assert answer["result"]["rows"]


def test_only_admins_can_switch_it(api, analyst):
    body = {"values": {SWITCH: False}, "reset": []}
    assert api.put("/api/settings", headers=analyst, json=body).status_code == 403


def test_the_change_is_recorded(api, admin):
    _switch(api, admin, False)
    changes = json.dumps(api.get("/api/audit", headers=admin).json())
    assert SWITCH in changes or "plain English" in changes


def test_ai_tools_get_the_text_too(api, admin, analyst, shop, model):
    secret = new_token(api, analyst)["secret"]
    answer, error = call(api, secret, "ask", question=QUESTION)
    assert error is None and answer["answer"] == TEXT and answer["rows"]
    _switch(api, admin, False)
    answer, _ = call(api, secret, "ask", question=QUESTION)
    assert "answer" not in answer and answer["rows"]


def test_a_query_of_ones_own_sends_nothing(api, analyst, shop, model):
    ran = api.post(f"/api/sources/{shop}/query", headers=analyst, json={"sql": QUERY})
    assert ran.status_code == 200 and model.asked_for_words == []


def _kept_texts(metastore):
    with metastore.pool.connection() as conn:
        rows = conn.execute(
            "SELECT answer_text, result_preview FROM query_history ORDER BY id"
        ).fetchall()
    return [value for row in rows for value in row.values() if value]


def test_a_deleted_chat_leaves_no_data_behind(api, analyst, shop, model, metastore):
    chat = _ask(api, analyst, shop)["conversation_id"]
    kept_chat = _ask(api, analyst, shop)["conversation_id"]
    assert kept_chat != chat and len(_kept_texts(metastore)) == 4
    deleted = api.delete(f"/api/conversations/{chat}", headers=analyst)
    assert deleted.status_code == 204
    assert len(_kept_texts(metastore)) == 2
    assert api.get("/api/history", headers=analyst).json()[1]["question"] == QUESTION


def test_a_removed_person_leaves_no_data_behind(
    api, admin, other, shop, model, metastore
):
    _ask(api, other, shop)
    people = api.get("/api/users", headers=admin).json()
    [person] = [each for each in people if each["email"] == "other@example.com"]
    removed = api.delete(f"/api/users/{person['id']}", headers=admin)
    assert removed.status_code == 204
    assert _kept_texts(metastore) == []


def test_without_chats_the_text_is_shown_but_not_kept(
    api, admin, analyst, shop, model, metastore
):
    off = {"values": {"memory.enabled": False}, "reset": []}
    assert api.put("/api/settings", headers=admin, json=off).status_code == 200
    assert _ask(api, analyst, shop)["text"] == TEXT
    assert TEXT not in _kept_texts(metastore)
