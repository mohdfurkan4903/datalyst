from collections.abc import Sequence

from datalyst.agent.prompts.text import one_line
from datalyst.core.models import GlossaryTerm, ValueHint, VerifiedQuery


def render_context(
    glossary: Sequence[GlossaryTerm] = (),
    hints: Sequence[ValueHint] = (),
    examples: Sequence[VerifiedQuery] = (),
) -> str:
    sections = [
        _section("Business terms:", [_render_term(term) for term in glossary]),
        _section(
            "Matching values found in the data:", [f"- {hint.text}" for hint in hints]
        ),
        _section("Verified examples:", [_render_example(each) for each in examples]),
    ]
    return "".join(sections)


def _section(heading: str, lines: list[str]) -> str:
    if not lines:
        return ""
    return "\n" + "\n".join([heading, *lines]) + "\n"


def _render_term(term: GlossaryTerm) -> str:
    sql = f" (SQL: {one_line(term.sql_hint)})" if term.sql_hint else ""
    return f"- {term.term}: {one_line(term.definition)}{sql}"


def _render_example(example: VerifiedQuery) -> str:
    query = example.sql.strip()
    language = "javascript" if query.startswith("db.") else "sql"
    return f"Q: {example.question}\n```{language}\n{query}\n```"
