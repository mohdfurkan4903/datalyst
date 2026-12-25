from dataclasses import dataclass, field

from datalyst import telemetry
from datalyst.config import Settings
from datalyst.core.exceptions import DatalystError, LLMError, MetastoreError
from datalyst.core.models import AnalysisResult, DataSourceInfo, LLMDataPolicy, Turn
from datalyst.metastore import Metastore
from datalyst.security import Principal
from datalyst.services.analyst import AnalystService
from datalyst.services.configuration import ConfigService
from datalyst.services.memory import MemoryService
from datalyst.services.public_errors import public_message
from datalyst.services.questions.chats import Chats
from datalyst.services.questions.preview import preview_of
from datalyst.services.registry import AnalystRegistry

NO_CHAT = (
    "Declined: chat memory is switched off, so an instruction only counts in the "
    "same message as the question. Ask them together."
)
MODEL_FAILED = "The AI model could not answer this question."


@dataclass(frozen=True)
class AskedQuestion:
    text: str
    user_id: int
    source: DataSourceInfo
    analyst: AnalystService


@dataclass(frozen=True)
class ChatMemory:
    """What the assistant remembers for a question. Without a chat, nothing."""

    chat_id: int | None = None
    turns: list[Turn] = field(default_factory=list)
    saved: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # what this message changed


class QuestionAnswering:
    """Answers a question from one source, within its chat, and keeps the answer in
    the history."""

    def __init__(
        self,
        metastore: Metastore,
        registry: AnalystRegistry,
        config: ConfigService | None,
        memory: MemoryService,
        chats: Chats,
    ) -> None:
        self._metastore = metastore
        self._registry = registry
        self._config = config
        self._memory = memory
        self._chats = chats

    def answer(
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
        asked = AskedQuestion(question, principal.user.id, source, analyst)
        settings = self._config.current() if self._config else None
        if settings is None or not settings.memory_enabled:
            return self._answer(asked, ChatMemory())
        chat_id = self._chats.continue_or_start(
            asked.user_id, source_id, question, conversation_id
        )
        return self._answer_in_chat(asked, chat_id, settings)

    def _answer_in_chat(
        self, asked: AskedQuestion, chat_id: int, settings: Settings
    ) -> AnalysisResult:
        notes: list[str] = []
        if settings.memory_learn:
            with telemetry.step("remember") as span:
                notes, only_instruction, all_saved = self._memory.learn(
                    asked.user_id,
                    asked.source.id,
                    asked.analyst,
                    asked.text,
                    settings.memory_max_items,
                )
                telemetry.set_attributes(span, **{"datalyst.memory.notes": notes})
            if only_instruction:
                return self._note_instruction(asked, chat_id, notes, all_saved)
        turns = self._metastore.history.turns(chat_id, settings.memory_turns)
        saved = self._memory.for_prompt(asked.user_id, asked.source.id)
        return self._answer(asked, ChatMemory(chat_id, turns, saved, notes))

    def _note_instruction(
        self, asked: AskedQuestion, chat_id: int, notes: list[str], all_saved: bool
    ) -> AnalysisResult:
        """Nothing is looked up for a message that only says what to remember."""
        # The chat keeps the user's own words, whatever was saved of them.
        result = AnalysisResult(
            question=asked.text,
            source=asked.source.name,
            conversation_id=chat_id,
            memory_notes=notes,
            trace_id=telemetry.current_trace_id(),
            noted=True,
        )
        self._metastore.history.record(asked.user_id, asked.source.id, result, chat_id)
        self._metastore.conversations.touch(chat_id)
        # Once all of it is saved, it holds for more than this chat.
        result.noted = not all_saved
        return result

    def _answer(self, asked: AskedQuestion, memory: ChatMemory) -> AnalysisResult:
        try:
            result = asked.analyst.ask(asked.text, memory.turns, memory.saved)
        except MetastoreError:
            raise  # where the failure would be saved
        except DatalystError as e:
            reason = MODEL_FAILED if isinstance(e, LLMError) else public_message(e)
            self._record_failure(asked, memory.chat_id, reason)
            e.conversation_id = memory.chat_id
            raise
        if result.noted and memory.chat_id is None:
            result.noted, result.error = False, NO_CHAT
        result.source = asked.source.name
        result.trace_id = telemetry.current_trace_id()
        result.conversation_id = memory.chat_id
        result.memory_notes = memory.notes
        may_keep_rows = asked.source.llm_data_policy == LLMDataPolicy.ROWS
        preview = preview_of(result) if may_keep_rows else None
        result.id = self._metastore.history.record(
            asked.user_id, asked.source.id, result, memory.chat_id, preview
        )
        if memory.chat_id is not None:
            self._metastore.conversations.touch(memory.chat_id)
        return result

    def _record_failure(
        self, asked: AskedQuestion, chat_id: int | None, reason: str
    ) -> None:
        failed = AnalysisResult(
            question=asked.text,
            error=reason,
            source=asked.source.name,
            trace_id=telemetry.current_trace_id(),
        )
        self._metastore.history.record(asked.user_id, asked.source.id, failed, chat_id)
