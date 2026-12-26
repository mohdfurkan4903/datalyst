from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from datalyst.agent.model_call import ask_model
from datalyst.agent.parsing import parse_rewrite
from datalyst.agent.prompts import (
    about_source,
    join_sections,
    parse_selection,
    render_candidates,
    render_rewrite_prompt,
    render_select_prompt,
)
from datalyst.agent.state import AgentState, said_before
from datalyst.agent.steps.showing_tables import show_tables
from datalyst.catalog import Candidates, SchemaRetriever
from datalyst.core.interfaces import DataSource


class TableFinder:
    """Finds the tables a question is about. In a large schema the model first puts
    the question into words to search for, and picks from the tables found when
    there are more than ``select_above``."""

    def __init__(
        self,
        llm: BaseChatModel,
        datasource: DataSource,
        retriever: SchemaRetriever,
        select_above: int,
    ) -> None:
        self._llm = llm
        self._datasource = datasource
        self._retriever = retriever
        self._select_above = select_above

    def rewrite(self, state: AgentState) -> AgentState:
        request = state["question"]
        if known := said_before(state):
            request = f"{known}\n\nQuestion: {request}"
        messages = [
            SystemMessage(render_rewrite_prompt(self._datasource.dialect)),
            HumanMessage(request),
        ]
        rewrite = parse_rewrite(ask_model(self._llm, messages))
        return {"rewritten_question": rewrite.question, "search_terms": rewrite.terms}

    def retrieve(self, state: AgentState) -> AgentState:
        terms = [state.get("rewritten_question") or "", *state.get("search_terms", [])]
        candidates = self._retriever.candidates(
            state["catalog"], state["question"], [term for term in terms if term]
        )
        if candidates.searched and len(candidates.tables) > self._select_above:
            return {"candidates": candidates, "selecting": True}
        if candidates.searched:
            tables = [*state.get("named", []), *self._likeliest(candidates)]
        else:
            tables = candidates.tables  # a small schema is shown whole, in its order
        return {
            "candidates": candidates,
            "selecting": False,
            **show_tables(self._retriever, state["catalog"], tables, candidates),
        }

    def select(self, state: AgentState) -> AgentState:
        candidates = state["candidates"]
        named = state.get("named", [])
        offered = list(dict.fromkeys([*named, *candidates.tables]))
        listing = render_candidates(state["catalog"], offered, candidates.value_hints)
        request = join_sections(
            about_source(state["catalog"].description),
            f"Candidates:\n{listing}",
            said_before(state),
            f"Question: {_question_in_both_wordings(state)}",
        )
        messages = [
            SystemMessage(render_select_prompt(self._datasource.dialect)),
            HumanMessage(request),
        ]
        chosen = parse_selection(ask_model(self._llm, messages), offered)
        if not chosen:
            chosen = self._likeliest(candidates)
        # What the user named reaches the model, whatever was chosen.
        selected = list(dict.fromkeys([*named, *chosen]))
        return {
            "selected": selected,
            **show_tables(self._retriever, state["catalog"], selected, candidates),
        }

    def _likeliest(self, candidates: Candidates) -> list[str]:
        return candidates.tables[: self._retriever.top_k]


def _question_in_both_wordings(state: AgentState) -> str:
    question = state["question"]
    rewritten = state.get("rewritten_question")
    if not rewritten or rewritten == question:
        return question
    return f"{rewritten}\nIn the user's words: {question}"
