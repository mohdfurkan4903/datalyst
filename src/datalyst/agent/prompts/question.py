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

RECHECK_PROMPT = """\
That query gives wrong numbers. {problem}

Write it again in two steps. First a subquery with each of those rows once, which also \
has the totals the question needs from the other table and the columns to group by. Then \
calculate every number from that subquery alone: outside it, join nothing that repeats \
its rows. Keep the filters as they are. To count the rows of the other table, count its \
own key. When the question needs totals of both tables, make one subquery for each, \
grouped by what they have in common, and join those.

Return the query inside a single ```{code_language} code block. Only when the question \
itself asks for the repeated rows to count several times, return the same query."""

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


def render_recheck(problem: str, code_language: str) -> str:
    """Asks to correct a query that would run, but uses the same row several times."""
    return RECHECK_PROMPT.format(problem=problem, code_language=code_language)


def render_unknown(names: Sequence[str] | None) -> str:
    if not names:
        return ""
    return (
        "Not in this database, though the user refers to them as a table or column: "
        + ", ".join(names[:UNKNOWN_NAMES_SHOWN])
        + ". If the question depends on one, say so instead of using another."
    )
