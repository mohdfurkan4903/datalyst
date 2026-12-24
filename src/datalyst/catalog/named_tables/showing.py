from collections.abc import Sequence

from datalyst.catalog.named_tables.finding import named_tables
from datalyst.catalog.search import tokenize
from datalyst.core.models import DataSchema

MAX_SHOWN = 12


def tables_to_show(
    schema: DataSchema,
    question: str,
    earlier: Sequence[str] = (),
    memories: Sequence[str] = (),
    limit: int = MAX_SHOWN,
    questions: Sequence[str] = (),
) -> list[str]:
    """Named tables the model must always see: search ranks tables by how well they
    match, and could miss one named in an earlier message or a saved definition.

    The most binding come first: this question, then the instructions of the chat
    (``earlier``) from the latest back, then saved memories closest to the question,
    then the chat's other ``questions``."""
    asked = [question, *reversed(questions)]
    told = [*reversed(earlier), *closest_first(memories, question)]
    found: dict[str, None] = {}
    for text in (question, *told, *asked[1:]):
        # A question is also searched, and the model picks from what is found;
        # only a certain name may overrule it.
        found.update(dict.fromkeys(named_tables(schema, text, certain=text in asked)))
        if len(found) >= limit:
            break
    return list(found)[:limit]


def closest_first(memories: Sequence[str], question: str) -> list[str]:
    """The memories that share the most words with the question come first."""
    asked = set(tokenize(question))
    return sorted(
        memories,
        key=lambda memory: len(asked & set(tokenize(memory))),
        reverse=True,
    )
