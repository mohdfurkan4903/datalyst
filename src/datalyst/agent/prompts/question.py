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

REPEATED_ROWS_PROMPT = """\
That query gives wrong numbers. {problem}

Write it again in two steps. First a subquery with each of those rows once, which also \
has the totals the question needs from the other table and the columns to group by. Then \
calculate every number from that subquery alone: outside it, join nothing that repeats \
its rows. Keep the filters of that last query and add none, also none that an earlier \
query had. To count the rows of the other table, count its \
own key. When the question needs totals of both tables, make one subquery for each, \
grouped by what they have in common, and join those.

Return the query inside a single ```{code_language} code block. Only when the question \
itself asks for the repeated rows to count several times, return the same query."""

FILTER_PROMPT = """\
That query may leave out rows the question asks for. {problem}

Such a note is about one figure. Compare it with what the question asks for. A \
follow-up ("only the top 2", "and by month?") asks for the figure of the question \
before it:
- The question asks for that figure, also in other words or as a part of the answer \
(sales or turnover for revenue, the average value of an order): return the same query.
- The note says that these rows never count for anything, such as test data: return the \
same query.
- The user, a business term or a verified example asks for this filter here: return the \
same query.
- The question asks for that figure and also for others, such as the number of orders or \
customers: those count every row. Take the filter out of WHERE and use it only inside \
the figure of the note: SUM(CASE WHEN <filter> THEN <amount> END).
- The question asks only for something else, such as how many orders, customers or units \
there are: return the query without this filter, also not in a CASE, and change nothing \
else.

Return the query inside a single ```{code_language} code block."""

WRONG_LEVEL_PROMPT = """\
That query may calculate at the wrong level. {problem}

Compare it with what the question asks for:
- One number about all of them, such as how many customers did something: put this query \
into a subquery and count its rows.
- An average per order, customer or the like: first the total of each one in a subquery, \
then the average of those totals.
- One row for each: also show which one it is about.
- Exactly what the query gives, such as the average price of a single item: return the \
same query.

Keep the filters as they are. Return the query inside a single ```{code_language} code \
block."""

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


def render_repeated_rows(problem: str, code_language: str) -> str:
    """Asks to correct a query that would run, but uses the same row several times."""
    return REPEATED_ROWS_PROMPT.format(problem=problem, code_language=code_language)


def render_wrong_level(problem: str, code_language: str) -> str:
    """Asks to calculate per order or customer, when the question means that."""
    return WRONG_LEVEL_PROMPT.format(problem=problem, code_language=code_language)


def render_filter_from_note(problem: str, code_language: str) -> str:
    """Asks whether a filter belongs to the question, or only to a note."""
    return FILTER_PROMPT.format(problem=problem, code_language=code_language)


def render_unknown(names: Sequence[str] | None) -> str:
    if not names:
        return ""
    return (
        "Not in this database, though the user refers to them as a table or column: "
        + ", ".join(names[:UNKNOWN_NAMES_SHOWN])
        + ". If the question depends on one, say so instead of using another."
    )
