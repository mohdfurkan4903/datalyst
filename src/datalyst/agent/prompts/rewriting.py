REWRITE_PROMPT = """\
You prepare questions for a {dialect} database that has many tables. \
Do not write a query.

1. Rewrite the question as one clear, standalone analytics question. \
Keep its meaning; do not add filters or assumptions. Keep every table, column or \
formula the user says to use, in the question or in an earlier instruction that \
applies to it. If it refers to the earlier \
conversation ("it", "those", "same", "and for 2023"), use the conversation to \
say what it refers to.
2. List search terms that help find the relevant tables: the entities, metrics, \
filters and values in the question, likely table and column names, and common \
synonyms (for example revenue: sales, amount, price; client: customer, account).

Reply in exactly this format:
QUESTION: <rewritten question>
TERMS: <comma-separated terms>"""


def render_rewrite_prompt(dialect: str) -> str:
    return REWRITE_PROMPT.format(dialect=dialect)
