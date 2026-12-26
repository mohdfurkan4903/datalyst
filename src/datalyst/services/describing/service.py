import logging
from collections.abc import Callable, Sequence
from datetime import timedelta

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage

from datalyst.agent.model_call import ask_model
from datalyst.core.exceptions import ConfigurationError, LLMError, NotFoundError
from datalyst.core.models import (
    ColumnRef,
    DataSchema,
    GlossaryTerm,
    SuggestedDescription,
    SuggestedLink,
    Suggestions,
)
from datalyst.llm import create_chat_model
from datalyst.llm.usage import counted
from datalyst.metastore import Metastore
from datalyst.metastore.repositories.catalog import Approved, ApprovedDescription
from datalyst.services.configuration import ConfigService
from datalyst.services.describing.known_names import KnownNames, column_of
from datalyst.services.describing.prompt import (
    RETRY_PROMPT,
    SORT_PROMPT,
    render_request,
)
from datalyst.services.describing.reply import parse_suggestions
from datalyst.services.describing.shown_tables import show_source
from datalyst.services.registry import AnalystRegistry
from datalyst.sync import embed_source_request

logger = logging.getLogger(__name__)

PURPOSE = "describe_in_words"  # what the model calls were for, in the usage table
NO_TABLES = "Datalyst hasn't read the tables of this source yet. Try again in a minute."


class DescribingService:
    def __init__(
        self,
        metastore: Metastore,
        registry: AnalystRegistry,
        config: ConfigService,
        model: Callable[[], BaseChatModel] | None = None,
    ) -> None:
        self._metastore = metastore
        self._registry = registry
        self._config = config
        self.model = model or self._configured_model

    def suggest(self, source_id: int, words: str) -> Suggestions:
        """Sorts an admin's words into descriptions, terms and links. Saves nothing."""
        source = self._metastore.sources.get(source_id)
        schema = self._registry.get(source).schema()
        if not schema.tables:
            raise ConfigurationError(NO_TABLES)
        glossary = self._metastore.knowledge.glossary(source_id)
        shown = show_source(source.name, schema, glossary, words)
        messages = [
            SystemMessage(SORT_PROMPT),
            HumanMessage(render_request(shown, words)),
        ]
        with counted(PURPOSE, self._metastore.usage.record, source_id):
            return _ask(self.model(), messages, schema, glossary)

    def save(self, source_id: int, checked: Suggestions, author: str) -> None:
        """Saves what the admin approved: all of it, or nothing if any of it can't be."""
        source = self._metastore.sources.get(source_id)
        names = KnownNames(self._registry.get(source).schema())
        approved = Approved(
            descriptions=[
                _approved_description(each, names) for each in checked.descriptions
            ],
            terms=[
                GlossaryTerm(
                    term=each.term, definition=each.definition, created_by=author
                )
                for each in checked.terms
            ],
            links=[_approved_link(each, names) for each in checked.links],
        )
        self._metastore.catalog.save_approved(source_id, approved)
        self._metastore.jobs.enqueue(embed_source_request(source_id, timedelta(0)))

    def _configured_model(self) -> BaseChatModel:
        return create_chat_model(self._config.current().describe_settings())


def _ask(
    llm: BaseChatModel,
    messages: list[BaseMessage],
    schema: DataSchema,
    glossary: Sequence[GlossaryTerm],
) -> Suggestions:
    """Gives the model a second chance if its first reply can't be used."""
    first_reply = ask_model(llm, messages)
    try:
        return parse_suggestions(first_reply, schema, glossary)
    except ValueError as e:
        logger.warning("The model's suggestions could not be read: %s", e)
        complaint = RETRY_PROMPT.format(error=e)
    second_reply = ask_model(
        llm, [*messages, AIMessage(first_reply), HumanMessage(complaint)]
    )
    try:
        return parse_suggestions(second_reply, schema, glossary)
    except ValueError as e:
        raise LLMError(f"Unusable suggestions from the model: {e}") from e


def _approved_description(
    each: SuggestedDescription, names: KnownNames
) -> ApprovedDescription:
    if each.table is None:
        if each.column is not None:
            raise ConfigurationError("A column needs its table.")
        return ApprovedDescription(table=None, column=None, text=each.text)
    table = names.table(each.table)
    if table is None:
        raise _gone(f"The table {each.table}")
    if each.column is None:
        return ApprovedDescription(table.ref, None, each.text)
    column = column_of(table, each.column)
    if column is None:
        raise _gone(f"The column {each.table}.{each.column}")
    return ApprovedDescription(table.ref, column.name, each.text)


def _approved_link(
    each: SuggestedLink, names: KnownNames
) -> tuple[ColumnRef, ColumnRef]:
    child, parent = names.column(each.child), names.column(each.parent)
    if child is None or parent is None:
        raise _gone(f"The column {each.child if child is None else each.parent}")
    if child == parent:
        raise ConfigurationError("Choose two different columns to link.")
    return child, parent


def _gone(what: str) -> NotFoundError:
    return NotFoundError(f"{what} is not in this data source. Nothing was saved.")
