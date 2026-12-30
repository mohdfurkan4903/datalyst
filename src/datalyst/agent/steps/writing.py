from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage

from datalyst.agent.model_call import ask_model
from datalyst.agent.parsing import extract_query, extract_refusal, is_noted
from datalyst.agent.prompts import (
    join_sections,
    render_correction,
    render_filter_from_note,
    render_question,
    render_repeated_rows,
    render_system_prompt,
    render_unknown,
    render_wrong_level,
)
from datalyst.agent.state import AgentState, ErrorKind, said_before
from datalyst.core.interfaces import DataSource


class QueryWriter:
    """Has the model write the query, and correct it when the last one failed."""

    def __init__(self, llm: BaseChatModel, datasource: DataSource) -> None:
        self._llm = llm
        self._datasource = datasource

    def write(self, state: AgentState) -> AgentState:
        messages = list(state.get("messages") or self._first_messages(state))
        if error := state.get("error"):
            messages.append(HumanMessage(self._correction(error, state)))
        reply = ask_model(self._llm, messages)
        return {
            "messages": [*messages, AIMessage(reply)],
            "attempts": state.get("attempts", 0) + 1,
            "result": None,
            "heal_schema": None,
            **_read_reply(reply),
        }

    def _correction(self, error: str, state: AgentState) -> str:
        language = self._datasource.code_language
        match state.get("error_kind"):
            case ErrorKind.REPEATED_ROWS:
                return render_repeated_rows(error, language)
            case ErrorKind.WRONG_LEVEL:
                return render_wrong_level(error, language)
            case ErrorKind.FILTER_FROM_NOTE:
                return render_filter_from_note(error, language)
        return render_correction(error, language, state.get("heal_schema"))

    def _first_messages(self, state: AgentState) -> list[BaseMessage]:
        source = self._datasource
        instructions = render_system_prompt(
            source.dialect,
            source.query_language,
            default_schema=source.default_schema,
            text_date_function=source.text_date_function,
            row_limit_syntax=source.row_limit_syntax,
            table_rule=source.table_rule,
            query_guide=source.query_guide,
            code_language=source.code_language,
        )
        context = state.get("context", "")
        about_the_user = join_sections(
            said_before(state), render_unknown(state.get("unknown"))
        )
        if about_the_user:
            context = f"{context}\n{about_the_user}\n"
        question = render_question(state["schema"], context, state["question"])
        return [SystemMessage(instructions), HumanMessage(question)]


def _read_reply(reply: str) -> AgentState:
    if is_noted(reply):
        return {"query": None, "error": None, "error_kind": None, "noted": True}
    if reason := extract_refusal(reply):
        return {
            "query": None,
            "error": f"Declined: {reason}",
            "error_kind": ErrorKind.REFUSED,
        }
    return {"query": extract_query(reply), "error": None, "error_kind": None}
