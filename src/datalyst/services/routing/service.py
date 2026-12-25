"""Which data source a question belongs to, when the person didn't say.

Keyword search over everything known about the sources narrows them down, then one
small AI call picks. Only the metastore is read, never the databases themselves.
"""

import logging
from collections.abc import Callable, Sequence

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from datalyst import telemetry
from datalyst.core.exceptions import ConfigurationError, brief
from datalyst.core.models import DataSourceInfo
from datalyst.llm import create_chat_model
from datalyst.llm.messages import message_text
from datalyst.metastore import Metastore
from datalyst.security import Principal
from datalyst.services.configuration import ConfigService
from datalyst.services.routing.kept_indexes import KeptIndexes
from datalyst.services.routing.model_choice import (
    ROUTE_PROMPT,
    Pick,
    parse_pick,
    render_sources,
)
from datalyst.services.routing.route import (
    Route,
    route_by_pick,
    route_by_search,
    route_by_unreadable_answer,
    route_without_choice,
)
from datalyst.services.routing.source_index import RankedSource

logger = logging.getLogger(__name__)

MAX_OFFERED = 10
# The person is waiting, and the search has an answer already.
MODEL_TIMEOUT_SECONDS = 30.0
MODEL_RETRIES = 1


class RoutingService:
    def __init__(
        self,
        metastore: Metastore,
        config: ConfigService | None = None,
        model: Callable[[], BaseChatModel] | None = None,
    ) -> None:
        self._metastore = metastore
        self._config = config
        self.model = model or self._configured_model
        self._indexes = KeptIndexes(metastore)

    def usable(self, principal: Principal) -> list[DataSourceInfo]:
        return [
            source
            for source in self._metastore.sources.all()
            if principal.can_use(source.id)
        ]

    def route(self, principal: Principal, question: str) -> Route:
        sources = self.usable(principal)
        if len(sources) < 2:
            return route_without_choice(sources)
        with telemetry.step("choose source") as span:
            ranked = self._indexes.index_of(sources).rank(question, sources)
            route = self._choose(question, ranked)
            likeliest = [source.name for source in route.sources[:MAX_OFFERED]]
            telemetry.set_attributes(
                span,
                **{
                    "datalyst.sources": likeliest,
                    "datalyst.confident": route.confident,
                    "datalyst.matched": route.matched,
                },
            )
            return route

    def _choose(self, question: str, ranked: list[RankedSource]) -> Route:
        offered = ranked[:MAX_OFFERED]
        try:
            pick = self._ask_model(question, offered)
        except ConfigurationError:  # no AI model is set up
            return route_by_search(ranked)
        except Exception as e:  # noqa: BLE001 - each provider raises its own errors
            logger.warning("The AI model could not choose a source: %s", brief(e))
            return route_by_search(ranked)
        if pick is None:
            return route_by_unreadable_answer(ranked)
        return route_by_pick(pick, offered, ranked)

    def _ask_model(self, question: str, offered: Sequence[RankedSource]) -> Pick | None:
        reply = self.model().invoke(
            [
                SystemMessage(ROUTE_PROMPT),
                HumanMessage(f"{render_sources(offered)}\n\nQuestion: {question}"),
            ]
        )
        names = [ranked.source.name for ranked in offered]
        return parse_pick(message_text(reply), names)

    def _configured_model(self) -> BaseChatModel:
        if self._config is None:
            raise ConfigurationError("No AI model is set up.")
        settings = self._config.current()
        quick = {
            "llm_timeout_seconds": min(
                settings.llm_timeout_seconds, MODEL_TIMEOUT_SECONDS
            ),
            "llm_max_retries": min(settings.llm_max_retries, MODEL_RETRIES),
        }
        return create_chat_model(settings.model_copy(update=quick))
