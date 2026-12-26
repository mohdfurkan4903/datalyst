from datalyst.config.option_definition import Option
from datalyst.config.options.ai_models import DESCRIBE, EMBEDDINGS, LLM, READING, VOICE
from datalyst.config.options.answering import AGENT, ANSWERS, MEMORY, QUERY, RETRIEVAL
from datalyst.config.options.server import AUTH, FILES, MCP, SYNC, TRACING
from datalyst.config.settings import Settings
from datalyst.core.exceptions import ConfigurationError

SECTIONS: dict[str, str] = {
    "llm": "Model that answers questions",
    "describe": "Background table and column descriptions",
    "embeddings": "Meaning-based search",
    "agent": "Question answering",
    "answers": "Answers in plain English",
    "retrieval": "Choosing the tables a question needs",
    "query": "Running queries on data sources",
    "sync": "Background worker",
    "memory": "Chat and long-term memory",
    "voice": "Asking by voice",
    "reading": "Reading answers aloud",
    "files": "Uploaded files",
    "auth": "Sign-in",
    "tracing": "Tracing and logs",
    "mcp": "AI tools (MCP)",
}

OPTIONS: tuple[Option, ...] = (
    *LLM,
    *DESCRIBE,
    *EMBEDDINGS,
    *AGENT,
    *ANSWERS,
    *RETRIEVAL,
    *QUERY,
    *SYNC,
    *MEMORY,
    *VOICE,
    *READING,
    *FILES,
    *AUTH,
    *TRACING,
    *MCP,
)

OPTIONS_BY_NAME: dict[str, Option] = {option.name: option for option in OPTIONS}

assert {o.field for o in OPTIONS} == set(Settings.model_fields), (
    "Options and Settings differ"
)


def option(name: str) -> Option:
    try:
        return OPTIONS_BY_NAME[name]
    except KeyError:
        raise ConfigurationError(f"Unknown setting '{name}'.") from None
