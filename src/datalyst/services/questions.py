import json

from datalyst import telemetry
from datalyst.core.exceptions import ConfigurationError, LLMError, NotFoundError
from datalyst.core.models import (
    AnalysisResult,
    DataSchema,
    LLMDataPolicy,
    QueryResult,
)
from datalyst.llm.speech import transcribe
from datalyst.metastore import Metastore
from datalyst.metastore.repositories.history import status_of
from datalyst.security import Principal
from datalyst.services.configuration import ConfigService
from datalyst.services.memory import MemoryService
from datalyst.services.registry import AnalystRegistry

PREVIEW_ROWS = 3
PREVIEW_CHARS = 300
NO_CHAT = (
    "Declined: chat memory is switched off, so an instruction only counts in the "
    "same message as the question. Ask them together."
)


class QuestionService:
    def __init__(
        self,
        metastore: Metastore,
        registry: AnalystRegistry,
        config: ConfigService | None = None,
    ) -> None:
        self._metastore = metastore
        self._registry = registry
        self._config = config
        self.memory = MemoryService(metastore)

    def ask(
        self,
        principal: Principal,
        source_id: int,
        question: str,
        conversation_id: int | None = None,
    ) -> AnalysisResult:
        with telemetry.operation(
            telemetry.OPERATION_QUESTION,
            "question",
            user_id=principal.user.id,
            source_id=source_id,
            summary=question,
            **{"datalyst.question": question},
        ) as span:
            result = self._ask(principal, source_id, question, conversation_id)
            status = answer_status(result)
            telemetry.set_attributes(
                span,
                **{
                    "datalyst.status": status,
                    "datalyst.history_id": result.id,
                    "datalyst.conversation_id": result.conversation_id,
                    "datalyst.sql": result.query,
                    "datalyst.attempts": result.attempts,
                    "datalyst.row_count": result.result.row_count
                    if result.result
                    else None,
                },
            )
            if status == "error":
                telemetry.fail(span, result.error or "The question failed.")
            return result

    def _ask(
        self,
        principal: Principal,
        source_id: int,
        question: str,
        conversation_id: int | None,
    ) -> AnalysisResult:
        principal.require_source(source_id)
        source = self._metastore.sources.get(source_id)
        analyst = self._registry.get(source)
        # Before a chat is created for a question nobody can answer.
        analyst.require_agent()
        settings = self._config.current() if self._config else None
        user_id = principal.user.id

        remembering = bool(settings and settings.memory_enabled)
        chat = (
            self._conversation(user_id, source_id, question, conversation_id)
            if remembering
            else None
        )
        notes: list[str] = []
        if remembering and settings.memory_learn:
            with telemetry.step("remember") as span:
                notes, only_instruction, saved = self.memory.learn(
                    user_id, source_id, analyst, question, settings.memory_max_items
                )
                telemetry.set_attributes(span, **{"datalyst.memory.notes": notes})
            if only_instruction:
                # The chat keeps the user's own words, whatever was saved of them.
                noted = AnalysisResult(
                    question=question,
                    source=source.name,
                    conversation_id=chat,
                    memory_notes=notes,
                    trace_id=telemetry.current_trace_id(),
                    noted=True,
                )
                self._metastore.history.record(user_id, source_id, noted, chat)
                self._metastore.conversations.touch(chat)
                noted.noted = not saved
                return noted

        turns = (
            self._metastore.history.turns(chat, settings.memory_turns) if chat else []
        )
        memories = self.memory.for_prompt(user_id, source_id) if remembering else []
        try:
            result = analyst.ask(question, turns, memories)
        except LLMError as e:
            failed = AnalysisResult(
                question=question,
                error="The AI model could not answer this question.",
                source=source.name,
                trace_id=telemetry.current_trace_id(),
            )
            failed.id = self._metastore.history.record(user_id, source_id, failed, chat)
            e.conversation_id = chat
            raise
        if result.noted and chat is None:
            result.noted, result.error = False, NO_CHAT
        result.source = source.name
        result.trace_id = telemetry.current_trace_id()
        result.conversation_id = chat
        result.memory_notes = notes
        preview = (
            _preview(result.result)
            if result.success and source.llm_data_policy == LLMDataPolicy.ROWS
            else None
        )
        result.id = self._metastore.history.record(
            user_id, source_id, result, chat, preview
        )
        if chat:
            self._metastore.conversations.touch(chat)
        return result

    def run_sql(self, principal: Principal, source_id: int, sql: str) -> QueryResult:
        with telemetry.operation(
            telemetry.OPERATION_QUERY,
            "query",
            user_id=principal.user.id,
            source_id=source_id,
            summary=sql,
        ) as span:
            principal.require_source(source_id)
            source = self._metastore.sources.get(source_id)
            result = self._registry.get(source).run_sql(sql)
            result.trace_id = telemetry.current_trace_id()
            telemetry.set_attributes(span, **{"datalyst.row_count": result.row_count})
            return result

    def transcribe(
        self, principal: Principal, source_id: int, audio: bytes, filename: str
    ) -> str:
        principal.require_source(source_id)
        if self._config is None:
            raise ConfigurationError("Voice is not set up.")
        terms = [t.term for t in self._metastore.knowledge.glossary(source_id)]
        tables = [t.name for t in self.schema(principal, source_id).tables]
        with telemetry.step("transcribe", **{"datalyst.audio_bytes": len(audio)}):
            return transcribe(
                self._config.current(), audio, filename, [*terms, *tables]
            )

    def schema(self, principal: Principal, source_id: int) -> DataSchema:
        principal.require_source(source_id)
        source = self._metastore.sources.get(source_id)
        return self._registry.get(source).schema()

    def _conversation(
        self, user_id: int, source_id: int, question: str, conversation_id: int | None
    ) -> int:
        chats = self._metastore.conversations
        if conversation_id is None:
            return chats.create(user_id, source_id, question).id
        chat = chats.get(conversation_id)
        if chat.user_id != user_id or chat.source_id != source_id:
            raise NotFoundError(f"Chat {conversation_id} does not exist.")
        return chat.id


def answer_status(result: AnalysisResult) -> str:
    """success, declined or error; noted for an instruction about later questions
    of the chat; or remembered for one saved to long-term memory only."""
    if not result.noted and result.result is None and result.error is None:
        return "remembered"
    return status_of(result)


def _preview(result: QueryResult | None) -> str | None:
    """The first few rows, compactly, for the assistant to refer back to."""
    if result is None or not result.rows:
        return None
    shown = result.model_dump(mode="json")["rows"][:PREVIEW_ROWS]
    text = f"columns {result.columns}: {json.dumps(shown, default=str)}"
    return text[:PREVIEW_CHARS]
