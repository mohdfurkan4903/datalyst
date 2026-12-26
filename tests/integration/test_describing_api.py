"""Describing a source in one's own words, from the AI model's reply to the answers."""

import json

import pytest

from datalyst.core.exceptions import ConfigurationError, LLMError, LLMRateLimitedError
from tests.unit.fakes import RecordingLLM

pytestmark = pytest.mark.integration

REPLY = {
    "source": "Sales of the shop, in euros",
    "tables": {
        "public.orders": {
            "description": "One row per checkout, also unpaid ones",
            "columns": {"status": "paid means the money arrived"},
        }
    },
    "terms": {"Revenue": "Paid orders only"},
    "links": [{"from": "public.order_items.id", "to": "public.orders.id"}],
    "not_placed": ["The warehouse"],
}


@pytest.fixture
def model(api):
    """Replies as told, instead of a real model."""
    describing = api.app.state.services.describing

    def reply_with(*replies):
        llm = RecordingLLM(*replies)
        describing.model = lambda: llm
        return llm

    return reply_with


def _suggest(api, who, shop, text="Orders has one row per checkout"):
    url = f"/api/sources/{shop}/suggestions"
    return api.post(url, headers=who, json={"text": text})


def _save(api, who, shop, **checked):
    url = f"/api/sources/{shop}/suggestions/save"
    return api.post(url, headers=who, json=checked)


def _only_checked(suggested):
    """As the web app sends them back."""
    return {
        "descriptions": [
            {name: each[name] for name in ("table", "column", "text")}
            for each in suggested["descriptions"]
        ],
        "terms": [
            {name: each[name] for name in ("term", "definition")}
            for each in suggested["terms"]
        ],
        "links": suggested["links"],
    }


def _known(api, who, shop):
    source = f"/api/sources/{shop}"
    api.get(f"{source}/tables", headers=who)  # reads the structure
    table = api.get(f"{source}/tables/public.orders", headers=who).json()
    return {
        "source": api.get(source, headers=who).json()["description"],
        "table": table["description"],
        "status": next(c for c in table["columns"] if c["name"] == "status"),
        "terms": api.get(f"{source}/glossary", headers=who).json(),
        "links": api.get(f"{source}/relationships", headers=who).json(),
    }


def test_words_become_suggestions_and_are_saved_once_checked(api, admin, shop, model):
    llm = model(json.dumps(REPLY))
    before = _known(api, admin, shop)
    suggested = _suggest(api, admin, shop)
    assert suggested.status_code == 200, suggested.text
    assert "Orders has one row per checkout" in llm.prompts[0]
    assert suggested.json()["not_placed"] == ["The warehouse"]
    assert _known(api, admin, shop) == before  # nothing is saved yet

    saved = _save(api, admin, shop, **_only_checked(suggested.json()))
    assert saved.status_code == 204, saved.text
    after = _known(api, admin, shop)
    assert after["source"] == "Sales of the shop, in euros"
    assert after["table"] == "One row per checkout, also unpaid ones"
    assert after["status"]["description"] == "paid means the money arrived"
    assert after["status"]["description_origin"] == "human"
    [term] = after["terms"]
    assert (term["term"], term["created_by"]) == ("Revenue", "admin@example.com")
    [link] = [each for each in after["links"] if each["origin"] == "human"]
    assert link["child"] == "public.order_items.id" and link["status"] == "active"

    # Said again, there is nothing left to suggest.
    model(json.dumps({**REPLY, "not_placed": []}))
    again = _suggest(api, admin, shop).json()
    assert again == {"descriptions": [], "terms": [], "links": [], "not_placed": []}


def test_all_is_saved_or_nothing(api, admin, shop):
    before = _known(api, admin, shop)
    good = {"table": "public.orders", "text": "New"}
    for bad in (
        {"descriptions": [good, {"table": "public.nope", "text": "x"}]},
        {
            "descriptions": [
                good,
                {"table": "public.orders", "column": "no", "text": "x"},
            ]
        },
        {"descriptions": [good], "links": [{"child": "a.b", "parent": "orders.id"}]},
    ):
        refused = _save(api, admin, shop, **bad)
        assert refused.status_code == 404 and "Nothing was saved" in refused.text
    same = {"child": "orders.id", "parent": "orders.id"}
    for bad in (
        {"descriptions": [good, {"column": "status", "text": "x"}]},
        {"descriptions": [good], "links": [same]},
    ):
        assert _save(api, admin, shop, **bad).status_code == 400
    assert _save(api, admin, shop, descriptions=[{"text": " "}]).status_code == 422
    assert _known(api, admin, shop) == before


def test_a_table_that_goes_away_meanwhile_undoes_the_rest(api, admin, shop):
    from datalyst.core.exceptions import NotFoundError
    from datalyst.core.models import GlossaryTerm, TableRef
    from datalyst.metastore.repositories.catalog import Approved, ApprovedDescription

    before = _known(api, admin, shop)
    gone = TableRef(schema_name="public", name="gone")
    approved = Approved(
        descriptions=[
            ApprovedDescription(None, None, "Half saved"),
            ApprovedDescription(gone, None, "x"),
        ],
        terms=[GlossaryTerm(term="t", definition="d")],
    )
    with pytest.raises(NotFoundError):
        api.app.state.services.metastore.catalog.save_approved(shop, approved)
    assert _known(api, admin, shop) == before


def test_a_term_keeps_its_query(api, admin, shop):
    body = {"definition": "All orders", "sql_hint": "SELECT 1"}
    api.put(f"/api/sources/{shop}/glossary/Revenue", headers=admin, json=body)
    terms = [{"term": "revenue", "definition": "Paid orders"}]
    assert _save(api, admin, shop, terms=terms).status_code == 204
    [term] = _known(api, admin, shop)["terms"]
    assert (term["definition"], term["sql_hint"]) == ("Paid orders", "SELECT 1")


def test_only_admins_may_describe(api, analyst, shop, model):
    llm = model("{}")
    assert _suggest(api, analyst, shop).status_code == 403
    assert _save(api, analyst, shop, descriptions=[{"text": "x"}]).status_code == 403
    url = f"/api/sources/{shop}/description"
    refused = api.put(url, headers=analyst, json={"description": "x"})
    assert refused.status_code == 403 and llm.prompts == []
    assert api.post(f"/api/sources/{shop}/suggestions", json={}).status_code == 401


def test_words_that_can_not_be_used(api, admin, shop, model):
    llm = model("{}")
    for text in ("", "  \n ", "x" * 20001):
        assert _suggest(api, admin, shop, text).status_code == 422
    assert _suggest(api, admin, 9999).status_code == 404
    assert llm.prompts == []


def test_the_model_gets_a_second_chance(api, admin, shop, model):
    llm = model("Sure!", '{"source": "Sales"}')
    suggested = _suggest(api, admin, shop).json()
    assert [each["text"] for each in suggested["descriptions"]] == ["Sales"]
    assert "no JSON object" in llm.prompts[1]
    model("Sure!", "Sorry")
    refused = _suggest(api, admin, shop)
    assert refused.status_code == 502 and "Sorry" not in refused.text


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (LLMError("down sk-secret"), 502),
        (LLMRateLimitedError("quota sk-secret"), 503),
        (ConfigurationError("No API key is set."), 400),
    ],
)
def test_a_model_that_is_not_there(api, admin, shop, error, status):
    def fail():
        raise error

    api.app.state.services.describing.model = fail
    refused = _suggest(api, admin, shop)
    assert refused.status_code == status and "sk-secret" not in refused.text


def test_the_description_of_a_source_by_hand(api, admin, analyst, shop):
    url = f"/api/sources/{shop}/description"

    def described():
        return api.get(f"/api/sources/{shop}", headers=analyst).json()["description"]

    assert described() is None
    text = " All sales, in euros "
    assert api.put(url, headers=admin, json={"description": text}).status_code == 204
    assert described() == "All sales, in euros"
    listed = api.get("/api/sources", headers=analyst).json()
    assert "All sales, in euros" in [source["description"] for source in listed]
    schema = api.app.state.services.metastore.catalog.load_schema(shop)
    assert schema.description == "All sales, in euros"
    for nothing in (None, "  "):
        api.put(url, headers=admin, json={"description": nothing})
        assert described() is None
    too_long = api.put(url, headers=admin, json={"description": "x" * 2001})
    assert too_long.status_code == 422
    missing = "/api/sources/9999/description"
    gone = api.put(missing, headers=admin, json={"description": "x"})
    assert gone.status_code == 404
