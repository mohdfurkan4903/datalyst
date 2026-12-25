"""Models that Datalyst works without. None if one is not set up."""

import logging

from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel

from datalyst.config import Settings
from datalyst.core.exceptions import ConfigurationError
from datalyst.llm import create_chat_model, create_embeddings

logger = logging.getLogger(__package__)


def description_model(settings: Settings) -> BaseChatModel | None:
    try:
        return create_chat_model(settings)
    except ConfigurationError as e:
        logger.warning("Descriptions are off: %s", e)
        return None


def embeddings_model(settings: Settings) -> Embeddings | None:
    try:
        return create_embeddings(settings)
    except ConfigurationError as e:
        logger.warning("Embeddings are off: %s", e)
        return None
