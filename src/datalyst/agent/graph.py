from collections.abc import Sequence

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from datalyst.agent.memory import (
    EXTRACT_PROMPT,
    MemoryUpdate,
    parse_memory_update,
    render_extract_input,
)
from datalyst.agent.model_call import ask_model
from datalyst.agent.starting_state import starting_state
from datalyst.agent.state import AgentState, ErrorKind
from datalyst.agent.step_tracing import traced
from datalyst.agent.steps import (
    CatalogHealer,
    QueryRunner,
    QueryWriter,
    ReadCatalogAgain,
    TableFinder,
)
from datalyst.catalog import SchemaRetriever
from datalyst.core.interfaces import DataSource
from datalyst.core.models import DataSchema, Memory, Turn

# The names of the steps, as they appear in traces.
REWRITE = "rewrite"
RETRIEVE = "retrieve"
SELECT = "select"
GENERATE = "generate"
VALIDATE = "validate"
EXECUTE = "execute"
HEAL = "heal"


class AnalystAgent:
    """Answers a question: finds the tables, has the model write a query, checks it,
    runs it, and goes back to the model when that fails."""

    def __init__(
        self,
        llm: BaseChatModel,
        datasource: DataSource,
        retriever: SchemaRetriever | None = None,
        max_attempts: int = 3,
        rewrite_question: bool = True,
        select_above: int = 12,
        healer: ReadCatalogAgain | None = None,
    ) -> None:
        self._llm = llm
        self._retriever = retriever or SchemaRetriever()
        self._max_attempts = max_attempts
        self._rewrite_question = rewrite_question
        self._tables = TableFinder(llm, datasource, self._retriever, select_above)
        self._writer = QueryWriter(llm, datasource)
        self._runner = QueryRunner(datasource, max_attempts)
        self._healer = CatalogHealer(healer, datasource, self._retriever)
        self._graph = self._build_graph()

    def run(
        self,
        question: str,
        catalog: DataSchema,
        turns: Sequence[Turn] = (),
        memories: Sequence[str] = (),
    ) -> AgentState:
        return self._graph.invoke(starting_state(question, catalog, turns, memories))

    def extract_memory(self, question: str, existing: Sequence[Memory]) -> MemoryUpdate:
        """What this message asks to remember or forget, if anything."""
        messages = [
            SystemMessage(EXTRACT_PROMPT),
            HumanMessage(render_extract_input(question, existing)),
        ]
        reply = ask_model(self._llm, messages)
        return parse_memory_update(reply, [memory.id for memory in existing])

    def _build_graph(self) -> CompiledStateGraph:
        steps = {
            REWRITE: self._tables.rewrite,
            RETRIEVE: self._tables.retrieve,
            SELECT: self._tables.select,
            GENERATE: self._writer.write,
            VALIDATE: self._runner.validate,
            EXECUTE: self._runner.execute,
            HEAL: self._healer.heal,
        }
        graph = StateGraph(AgentState)
        for name, step in steps.items():
            graph.add_node(name, traced(name, step))

        # Each of these functions decides between the steps in the list after it.
        choose = graph.add_conditional_edges
        choose(START, self._after_start, [REWRITE, RETRIEVE])
        graph.add_edge(REWRITE, RETRIEVE)
        choose(RETRIEVE, self._after_retrieve, [SELECT, GENERATE])
        graph.add_edge(SELECT, GENERATE)
        choose(GENERATE, self._after_generate, [VALIDATE, END])
        choose(VALIDATE, self._after_validate, [EXECUTE, GENERATE, END])
        choose(EXECUTE, self._after_execute, [HEAL, GENERATE, END])
        graph.add_edge(HEAL, GENERATE)
        return graph.compile()

    def _after_start(self, state: AgentState) -> str:
        if self._rewrite_question and self._retriever.needs_search(state["catalog"]):
            return REWRITE
        return RETRIEVE

    def _after_retrieve(self, state: AgentState) -> str:
        return SELECT if state["selecting"] else GENERATE

    def _after_generate(self, state: AgentState) -> str:
        if state.get("noted") or state.get("error_kind") == ErrorKind.REFUSED:
            return END
        return VALIDATE

    def _after_validate(self, state: AgentState) -> str:
        if not state.get("error"):
            return EXECUTE
        return GENERATE if self._has_attempts_left(state) else END

    def _after_execute(self, state: AgentState) -> str:
        if not state.get("error") or not self._has_attempts_left(state):
            return END
        if state.get("error_kind") == ErrorKind.UNREACHABLE:
            return END  # another query would only wait for the same connection
        return HEAL if self._healer.can_help(state) else GENERATE

    def _has_attempts_left(self, state: AgentState) -> bool:
        return state["attempts"] < self._max_attempts
