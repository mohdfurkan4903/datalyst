"""Which data source a question goes to when none was chosen."""

from types import SimpleNamespace

import pytest

from datalyst.core.exceptions import (
    ConfigurationError,
    LLMRateLimitedError,
    NotFoundError,
    PermissionDeniedError,
)
from datalyst.core.models import (
    AnalysisResult,
    Column,
    Conversation,
    DataSchema,
    DataSourceInfo,
    LLMDataPolicy,
    QueryResult,
    Role,
    Table,
    TableRef,
    User,
    VerifiedQuery,
)
from datalyst.security import Principal
from datalyst.services.questions import QuestionService
from datalyst.services.routing import MAX_OFFERED, RoutingService, parse_pick
from tests.unit.fakes import RecordingLLM

ANN = User(id=2, email="ann@example.com")
ADMIN = User(id=1, email="ada@example.com", role=Role.ADMIN)


def _table(name, *columns, about=None, values=()):
    return Table(
        schema_name="public",
        name=name,
        description=about,
        columns=[
            Column(name=c, data_type="text", sample_values=list(values))
            for c in columns
        ],
    )


SHOP = [
    _table("orders", "order_id", "customer_id", "total", about="One row per order"),
    _table("customers", "customer_id", "country", about="People who buy"),
    _table("products", "product_id", "price"),
]
PEOPLE = [
    _table("employees", "employee_id", "salary", "hired_on", about="Staff"),
    _table("leave_requests", "employee_id", "days", values=["sabbatical"]),
]
SUPPORT = [
    _table("tickets", "ticket_id", "customer_id", "priority"),
    _table("customers", "customer_id", "plan", about="Accounts with support"),
]


class Catalog:
    def __init__(self, tables):
        self.tables = tables
        self.loads = []

    def load_schema(self, source_id):
        self.loads.append(source_id)
        return DataSchema(tables=self.tables[source_id])

    def fingerprints(self, source_id):
        return {
            TableRef(schema_name="public", name=t.name): ""
            for t in self.tables[source_id]
        }


class Knowledge:
    def __init__(self):
        self.words = {}
        self.saved = {}

    def vocabulary(self, source_ids):
        return {i: self.words[i] for i in source_ids if i in self.words}

    def examples(self, source_id):
        return self.saved.get(source_id, [])


class Sources(list):
    def all(self):
        return list(self)

    def get(self, source_id):
        return next(s for s in self if s.id == source_id)


def _source(id, name, **more):
    return DataSourceInfo(id=id, name=name, kind="postgresql", **more)


@pytest.fixture
def store():
    chats = {
        5: Conversation(id=5, user_id=ANN.id, source_id=2, title="mine"),
        6: Conversation(id=6, user_id=ADMIN.id, source_id=2, title="not mine"),
    }

    def chat(chat_id):
        if chat_id not in chats:
            raise NotFoundError("no")
        return chats[chat_id]

    return SimpleNamespace(
        sources=Sources([_source(1, "shop"), _source(2, "hr"), _source(3, "helpdesk")]),
        catalog=Catalog({1: SHOP, 2: PEOPLE, 3: SUPPORT}),
        knowledge=Knowledge(),
        conversations=SimpleNamespace(get=chat),
        memories=None,
        usage=Usage(),
    )


class Usage(list):
    def record(self, source_id, calls):
        self.append((source_id, [c.purpose for c in calls]))


EVERYTHING = Principal(user=ANN, sources=frozenset({1, 2, 3}))


def no_model():
    raise ConfigurationError("No AI model is set up.")


def saying(*replies):
    llm = RecordingLLM(*replies)
    return llm, lambda: llm


def _names(route):
    return [s.name for s in route.sources]


# By the search alone ---------------------------------------------------------


@pytest.mark.parametrize(
    ("question", "best"),
    [
        ("What is the average salary of employees?", "hr"),
        ("How many orders are there?", "shop"),
        ("List the tickets by priority", "helpdesk"),
        ("How many products?", "shop"),
    ],
)
def test_without_a_model_a_clear_match_is_enough(store, question, best):
    route = RoutingService(store, model=no_model).route(EVERYTHING, question)
    assert _names(route)[0] == best and route.confident and route.matched
    assert len(route.sources) == 3


def test_without_a_model_a_word_two_sources_share_is_unclear(store):
    route = RoutingService(store, model=no_model).route(
        EVERYTHING, "How many customers do we have?"
    )
    assert not route.confident and route.matched
    assert set(_names(route)[:2]) == {"shop", "helpdesk"}


@pytest.mark.parametrize("question", ["Will it rain in Paris tomorrow?", "???", "the"])
def test_a_question_that_matches_nothing_has_no_best_guess(store, question):
    route = RoutingService(store, model=no_model).route(EVERYTHING, question)
    assert not route.confident and not route.matched


def test_one_shared_word_among_many_is_not_enough(store):
    route = RoutingService(store, model=no_model).route(
        EVERYTHING, "Which planet has the longest days and coldest nights in space?"
    )
    assert not route.confident


def test_many_tables_do_not_win_over_the_right_one(store):
    noise = [_table(f"customer_log_{i}", "customer_id") for i in range(80)]
    store.catalog.tables[3] = [*SUPPORT, *noise]
    route = RoutingService(store, model=no_model).route(
        EVERYTHING, "orders per customer country"
    )
    assert _names(route)[0] == "shop"


def test_business_terms_and_the_name_of_a_source_count(store):
    routing = RoutingService(store, model=no_model)
    assert _names(routing.route(EVERYTHING, "helpdesk overview"))[0] == "helpdesk"
    assert not routing.route(EVERYTHING, "What is our churn?").matched
    store.knowledge.words[3] = ["churn"]
    assert _names(routing.route(EVERYTHING, "What is our churn?"))[0] == "helpdesk"


def test_what_a_person_says_about_a_source_counts(store):
    routing = RoutingService(store, model=no_model)
    assert not routing.route(EVERYTHING, "wholesale turnover").matched
    # The same service: the change is noticed.
    store.sources[0] = _source(1, "shop", description="Turnover of our wholesale")
    assert _names(routing.route(EVERYTHING, "wholesale turnover"))[0] == "shop"
    llm, model = saying("SOURCE: 1\nOTHERS: NONE\nSURE: YES")
    RoutingService(store, model=model).route(EVERYTHING, "wholesale turnover")
    assert "1. shop: Turnover of our wholesale\n" in llm.prompts[0]


def test_a_source_without_tables_yet_can_be_found_by_name(store):
    store.sources.append(_source(4, "warehouse"))
    store.catalog.tables[4] = []
    everyone = Principal(user=ADMIN)
    route = RoutingService(store, model=no_model).route(everyone, "warehouse stock")
    assert _names(route)[0] == "warehouse"
    llm, model = saying("SOURCE: NONE\nOTHERS: NONE\nSURE: NO")
    RoutingService(store, model=model).route(everyone, "warehouse stock")
    assert "not known yet" in llm.prompts[0]


# With a model ----------------------------------------------------------------


def test_the_model_picks_from_what_the_search_found(store):
    llm, model = saying("SOURCE: 1\nOTHERS: NONE\nSURE: YES")
    route = RoutingService(store, model=model).route(EVERYTHING, "Who earns most?")
    assert route.confident and len(llm.prompts) == 1
    assert "public" not in llm.prompts[0]

    llm, model = saying("SOURCE: 1\nOTHERS: 2\nSURE: YES")
    route = RoutingService(store, model=model).route(EVERYTHING, "How many customers?")
    assert not route.confident and route.matched
    assert set(_names(route)[:2]) == {"shop", "helpdesk"}

    llm, model = saying("SOURCE: 1\nOTHERS: NONE\nSURE: NO")
    route = RoutingService(store, model=model).route(EVERYTHING, "salary")
    assert _names(route)[0] == "hr" and not route.confident


def test_the_model_can_find_what_shares_no_word_with_the_question(store):
    _, model = saying("SOURCE: hr\nOTHERS: NONE\nSURE: YES")
    route = RoutingService(store, model=model).route(EVERYTHING, "What is our payroll?")
    assert _names(route)[0] == "hr" and route.confident


def test_the_model_can_say_that_none_fits(store):
    _, model = saying("SOURCE: NONE\nOTHERS: NONE\nSURE: YES")
    route = RoutingService(store, model=model).route(EVERYTHING, "orders on the moon")
    assert not route.confident and not route.matched
    assert _names(route)[0] == "shop"


def test_a_good_match_is_still_suggested_when_the_model_sees_none(store):
    _, model = saying("SOURCE: NONE\nOTHERS: NONE\nSURE: YES")
    routing = RoutingService(store, model=model)
    route = routing.route(EVERYTHING, "How many customers are there?")
    assert route.matched and not route.confident
    assert set(_names(route)[:2]) == {"shop", "helpdesk"} and route.likely == 2


def test_the_model_sees_the_columns_a_question_is_about(store):
    wide = [f"field_{i}" for i in range(40)]
    store.catalog.tables[2] = [_table("employees", *wide, "salary", values=["91000"])]
    llm, model = saying("SOURCE: 1\nOTHERS: NONE\nSURE: YES")
    RoutingService(store, model=model).route(EVERYTHING, "What is the top salary?")
    prompt = llm.prompts[0]
    assert "- employees (salary, field_0, " in prompt
    assert "field_39" not in prompt and "91000" not in prompt


@pytest.mark.parametrize(
    "reply",
    ["SOURCE: 9\nSURE: YES", "SOURCE: payroll\nSURE: YES", "I would use the shop.", ""],
)
def test_an_answer_outside_the_list_is_never_acted_on(store, reply):
    _, model = saying(reply)
    route = RoutingService(store, model=model).route(EVERYTHING, "How many orders?")
    assert not route.confident and _names(route)[0] == "shop"


@pytest.mark.parametrize(
    "error", [LLMRateLimitedError("429"), TimeoutError(), KeyError()]
)
def test_a_failing_model_leaves_it_to_the_search(store, error):
    def failing(_):
        raise error

    routing = RoutingService(store, model=lambda: SimpleNamespace(invoke=failing))
    assert routing.route(EVERYTHING, "How many orders?").confident
    assert not routing.route(EVERYTHING, "How many customers?").confident


def test_only_a_few_sources_are_shown_to_the_model(store):
    for i in range(4, 40):
        store.sources.append(_source(i, f"archive {i}"))
        store.catalog.tables[i] = [_table(f"old_{i}", "id")]
    llm, model = saying("SOURCE: 1\nOTHERS: NONE\nSURE: YES")
    route = RoutingService(store, model=model).route(
        Principal(user=ADMIN), "average salary"
    )
    assert _names(route)[0] == "hr" and len(route.sources) == 39
    assert f"\n{MAX_OFFERED}. " in llm.prompts[0]
    assert f"\n{MAX_OFFERED + 1}. " not in llm.prompts[0]


@pytest.mark.parametrize(
    ("text", "best", "others", "sure"),
    [
        ("SOURCE: 2\nOTHERS: 1, 3\nSURE: NO", 1, [0, 2], False),
        ("**SOURCE:** 2 (hr)\n**OTHERS:** NONE\n**SURE:** yes", 1, [], True),
        ("Source: HR.\nSure: Yes", 1, [], True),
        ("SOURCE: 1\nOTHERS: 1, 8", 0, [], False),
        ("SOURCE: 3", 2, [], False),
    ],
)
def test_reading_the_models_answer(text, best, others, sure):
    pick = parse_pick(text, ["shop", "hr", "3"])
    assert (pick.best, pick.others, pick.sure) == (best, others, sure)


# What may be seen ------------------------------------------------------------


def test_sources_a_person_cannot_use_never_show(store):
    limited = Principal(user=ANN, sources=frozenset({1, 3}))
    llm, model = saying("SOURCE: 1\nOTHERS: NONE\nSURE: YES")
    route = RoutingService(store, model=model).route(limited, "average salary")
    assert set(_names(route)) == {"shop", "helpdesk"}
    assert "hr" not in llm.prompts[0].split() and "employees" not in llm.prompts[0]
    assert store.catalog.loads == [1, 3]


def test_values_from_the_data_are_not_sent_and_names_only_ignores_them(store):
    llm, model = saying("SOURCE: 1\nSURE: YES", "SOURCE: 1\nSURE: YES")
    routing = RoutingService(store, model=model)
    routing.route(EVERYTHING, "Who is away?")
    assert "sabbatical" not in llm.prompts[0]

    search = RoutingService(store, model=no_model)
    assert _names(search.route(EVERYTHING, "sabbatical"))[0] == "hr"
    store.sources[1] = _source(2, "hr", llm_data_policy=LLMDataPolicy.NAMES)
    assert not search.route(EVERYTHING, "sabbatical").matched


def test_the_index_is_kept_until_a_source_changes(store):
    routing = RoutingService(store, model=no_model)
    for _ in range(3):
        routing.route(EVERYTHING, "orders")
    assert store.catalog.loads == [1, 2, 3]
    store.sources[0] = _source(1, "shop", catalog_version=1)
    store.catalog.tables[1] = [*SHOP, _table("vouchers", "code")]
    assert _names(routing.route(EVERYTHING, "vouchers"))[0] == "shop"


# Asking ----------------------------------------------------------------------


@pytest.fixture
def asking(store, monkeypatch):
    """The question service, with only the answering itself left out."""

    def build(model=no_model):
        service = QuestionService(store, None, None, RoutingService(store, model=model))
        service.asked = []

        def answer(principal, source_id, question, conversation_id):
            principal.require_source(source_id)
            service.asked.append((source_id, question, conversation_id))
            return AnalysisResult(
                question=question,
                conversation_id=conversation_id or 9,
                result=QueryResult(columns=["n"], rows=[[1]], row_count=1),
            )

        monkeypatch.setattr(service._answering, "answer", answer)
        return service

    return build


def test_a_sure_question_is_answered_and_says_from_where(asking):
    service = asking()
    answered = service.ask_anywhere(EVERYTHING, "average salary of employees")
    assert answered.type == "answer" and answered.source.name == "hr"
    assert service.asked == [(2, "average salary of employees", None)]


def test_an_unsure_question_runs_nothing(asking):
    service = asking()
    offered = service.ask_anywhere(EVERYTHING, "How many customers?")
    assert offered.type == "suggestion" and service.asked == []
    names = {offered.source.name, *(s.name for s in offered.alternatives)}
    assert names == {"shop", "helpdesk"}  # hr has nothing to do with it

    one = service.ask_anywhere(
        EVERYTHING, "Which products exist in galaxies far beyond ours?"
    )
    assert one.source.name == "shop" and len(one.alternatives) == 2

    unrelated = service.ask_anywhere(EVERYTHING, "Will it rain?")
    assert unrelated.source is None and len(unrelated.alternatives) == 3
    assert service.asked == []


def test_a_chosen_source_and_a_follow_up_are_never_routed(asking):
    def unused():
        raise AssertionError("routed")

    service = asking(unused)
    service.ask_anywhere(EVERYTHING, "average salary", source_id=1)
    service.ask_anywhere(EVERYTHING, "How many orders?", conversation_id=5)
    assert service.asked == [
        (1, "average salary", None),
        (2, "How many orders?", 5),  # the chat is about hr
    ]


def test_someone_elses_chat_and_source_stay_closed(asking):
    service = asking()
    with pytest.raises(NotFoundError):
        service.ask_anywhere(EVERYTHING, "and now?", conversation_id=6)
    limited = Principal(user=ANN, sources=frozenset({1}))
    with pytest.raises(PermissionDeniedError):
        service.ask_anywhere(limited, "average salary", source_id=2)
    with pytest.raises(PermissionDeniedError):
        service.ask_anywhere(limited, "and now?", conversation_id=5)
    assert service.asked == []


def test_one_source_is_used_whatever_is_asked_and_none_is_explained(asking):
    def unused():
        raise AssertionError("routed")

    service = asking(unused)
    one = Principal(user=ANN, sources=frozenset({3}))
    assert service.ask_anywhere(one, "Will it rain?").source.name == "helpdesk"
    with pytest.raises(PermissionDeniedError, match="Ask an admin"):
        service.ask_anywhere(Principal(user=ANN), "How many orders?")


def test_examples_come_from_each_source_in_turn(asking, store):
    def example(id, table):
        return VerifiedQuery(
            id=id, question=f"q{id}", sql="", tables=[f"public.{table}"]
        )

    store.knowledge.saved = {
        1: [example(1, "orders"), example(2, "orders"), example(3, "dropped")],
        2: [example(4, "employees")],
    }
    service = asking()
    shown = service.examples_anywhere(EVERYTHING, 10)
    assert [(e.id, e.source.name) for e in shown] == [
        (1, "shop"),
        (4, "hr"),
        (2, "shop"),
    ]
    limited = Principal(user=ANN, sources=frozenset({2}))
    assert [e.id for e in service.examples_anywhere(limited, 10)] == [4]


def test_the_step_is_traced_in_the_question(asking):
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
        InMemorySpanExporter,
    )

    from datalyst import telemetry

    spans = InMemorySpanExporter()
    telemetry.configure("test", processors=[SimpleSpanProcessor(spans)], otlp=False)
    try:
        asking().ask_anywhere(EVERYTHING, "average salary of employees")
    finally:
        telemetry.shutdown()
    step, question = spans.get_finished_spans()
    assert step.name == "choose source"
    assert step.attributes["datalyst.sources"][0] == "hr"
    assert question.attributes[telemetry.SOURCE_ID] == 2
