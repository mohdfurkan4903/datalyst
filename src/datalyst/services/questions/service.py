from datalyst import telemetry
from datalyst.core.exceptions import ConfigurationError, PermissionDeniedError
from datalyst.core.models import (
    AnalysisResult,
    DataSchema,
    QueryResult,
    RoutedAnswer,
    SourceExample,
    SourceSuggestion,
)
from datalyst.llm.speech import transcribe
from datalyst.metastore import Metastore
from datalyst.security import Principal
from datalyst.services.configuration import ConfigService
from datalyst.services.memory import MemoryService
from datalyst.services.questions.answering import QuestionAnswering
from datalyst.services.questions.chats import Chats
from datalyst.services.questions.examples import examples_of_each
from datalyst.services.questions.in_turn import in_turn
from datalyst.services.questions.recording import recording
from datalyst.services.questions.suggesting import source_choice, suggest_sources
from datalyst.services.registry import AnalystRegistry
from datalyst.services.routing import RoutingService

NO_SOURCES = "You cannot use any data source yet. Ask an admin for access."


class QuestionService:
    """Everything people do with their sources: ask in writing or aloud, run a query
    of their own, and look at the tables."""

    def __init__(
        self,
        metastore: Metastore,
        registry: AnalystRegistry,
        config: ConfigService | None = None,
        routing: RoutingService | None = None,
    ) -> None:
        self._metastore = metastore
        self._registry = registry
        self._config = config
        self.memory = MemoryService(metastore)
        self.routing = routing or RoutingService(metastore, config)
        self._chats = Chats(metastore)
        self._answering = QuestionAnswering(
            metastore, registry, config, self.memory, self._chats
        )

    def ask(
        self,
        principal: Principal,
        source_id: int,
        question: str,
        conversation_id: int | None = None,
    ) -> AnalysisResult:
        with recording(
            self._metastore, principal.user.id, source_id, question
        ) as record:
            answer = self._answering.answer(
                principal, source_id, question, conversation_id
            )
            record.add_answer(answer)
            return answer

    def ask_anywhere(
        self,
        principal: Principal,
        question: str,
        source_id: int | None = None,
        conversation_id: int | None = None,
    ) -> RoutedAnswer | SourceSuggestion:
        """Answer from ``source_id``, from the chat's source, or else from the one the
        question seems to belong to. If that isn't clear, nothing is run and the
        likeliest sources come back instead."""
        with recording(
            self._metastore, principal.user.id, source_id, question
        ) as record:
            if source_id is None:
                found = self._find_source(principal, question, conversation_id)
                if isinstance(found, SourceSuggestion):
                    telemetry.set_attributes(
                        record.span, **{"datalyst.status": "suggestion"}
                    )
                    return found
                source_id = found
            telemetry.set_attributes(record.span, **{telemetry.SOURCE_ID: source_id})
            principal.require_source(source_id)
            source = self._metastore.sources.get(source_id)
            record.usage.source_id = source_id
            answer = self._answering.answer(
                principal, source_id, question, conversation_id
            )
            record.add_answer(answer)
            return RoutedAnswer(source=source_choice(source), answer=answer)

    def _find_source(
        self, principal: Principal, question: str, conversation_id: int | None
    ) -> int | SourceSuggestion:
        if conversation_id is not None:
            return self._chats.own(principal.user.id, conversation_id).source_id
        route = self.routing.route(principal, question)
        if not route.sources:
            raise PermissionDeniedError(NO_SOURCES)
        if not route.confident:
            return suggest_sources(question, route)
        return route.sources[0].id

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
        glossary = self._metastore.knowledge.glossary(source_id)
        tables = self.schema(principal, source_id).tables
        likely_words = [entry.term for entry in glossary]
        likely_words += [table.name for table in tables]
        return self._transcribe(audio, filename, likely_words)

    def transcribe_anywhere(
        self, principal: Principal, audio: bytes, filename: str
    ) -> str:
        """A question for a source not chosen yet. The hint has little room, so each
        source gives a word in turn."""
        words_of_each = [
            [
                source.name,
                *(term.term for term in self._metastore.knowledge.glossary(source.id)),
                *(
                    table.name
                    for table in self._metastore.catalog.fingerprints(source.id)
                ),
            ]
            for source in self.routing.usable(principal)
        ]
        return self._transcribe(audio, filename, in_turn(words_of_each))

    def _transcribe(self, audio: bytes, filename: str, likely_words: list[str]) -> str:
        if self._config is None:
            raise ConfigurationError("Voice is not set up.")
        with telemetry.step("transcribe", **{"datalyst.audio_bytes": len(audio)}):
            return transcribe(self._config.current(), audio, filename, likely_words)

    def examples_anywhere(
        self, principal: Principal, limit: int
    ) -> list[SourceExample]:
        """Saved examples of every source the person may use, one of each in turn."""
        return examples_of_each(self._metastore, self.routing.usable(principal), limit)

    def schema(self, principal: Principal, source_id: int) -> DataSchema:
        principal.require_source(source_id)
        source = self._metastore.sources.get(source_id)
        return self._registry.get(source).schema()
