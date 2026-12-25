from collections.abc import Sequence

UNKNOWN_NAMES_SHOWN = 5

USER_PROMPT = """\
Schema:
{schema}
{context}
Question: {question}"""

REPAIR_PROMPT = """\
That query failed.

Error: {error}

Return a corrected query inside a single ```{code_language} code block. If it fails \
because a table or column the user told you to use does not exist, do not replace it: \
reply as the rules say."""

HEALED_PROMPT = """\
That query failed because the database schema changed.

Error: {error}

The current definition of the tables involved:
{schema}

Return a corrected query inside a single ```{code_language} code block."""


def render_question(schema: str, context: str, question: str) -> str:
    return USER_PROMPT.format(schema=schema, context=context, question=question)


def render_correction(
    error: str, code_language: str, changed_schema: str | None = None
) -> str:
    """Asks for a better query. ``changed_schema`` is how the tables look now, when
    the query failed because they had changed."""
    if changed_schema:
        return HEALED_PROMPT.format(
            error=error, schema=changed_schema, code_language=code_language
        )
    return REPAIR_PROMPT.format(error=error, code_language=code_language)


def render_unknown(names: Sequence[str] | None) -> str:
    if not names:
        return ""
    return (
        "Not in this database, though the user refers to them as a table or column: "
        + ", ".join(names[:UNKNOWN_NAMES_SHOWN])
        + ". If the question depends on one, say so instead of using another."
    )
