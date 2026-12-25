import re
from collections import defaultdict
from collections.abc import Sequence

from datalyst.agent.prompts.text import one_line
from datalyst.core.models import DataSchema, Table, ValueHint

SELECT_NONE = "NONE"

SELECT_PROMPT = """\
You pick the tables needed to answer a question about a {dialect} database. \
Choose from the candidates only. Include lookup tables needed to decode codes or \
names, and tables needed to join the others. Always include a table the user says \
to use. Reply with the needed table names, \
one per line, most important first, and nothing else. Reply {none} if no \
candidate can answer the question."""

_SELECTED_LINE = re.compile(r"^[\s\-*\d.)]*`?([\w.\"]+)`?")


def render_select_prompt(dialect: str) -> str:
    return SELECT_PROMPT.format(dialect=dialect, none=SELECT_NONE)


def render_candidates(
    schema: DataSchema, names: Sequence[str], hints: Sequence[ValueHint] = ()
) -> str:
    tables = {table.qualified_name: table for table in schema.tables}
    lines = [_render_candidate(tables[name]) for name in names if name in tables]
    if hints:
        lines.append("Matching values: " + "; ".join(hint.text for hint in hints))
    return "\n".join(lines)


def _render_candidate(table: Table) -> str:
    about = f": {one_line(table.description)}" if table.description else ""
    columns = ", ".join(column.name for column in table.columns)
    return f"- {table.qualified_name}{about} | columns: {columns}"


def parse_selection(text: str, candidates: Sequence[str]) -> list[str]:
    """The candidates the model listed, in its order. It may leave out the schema of
    a table when only one candidate has that name."""
    candidate_called = _candidates_by_spelling(candidates)
    selected: dict[str, None] = {}
    for line in text.splitlines():
        if written := _SELECTED_LINE.match(line):
            spelling = written.group(1).replace('"', "").lower().rstrip(".")
            if name := candidate_called.get(spelling):
                selected.setdefault(name)
    return list(selected)


def _candidates_by_spelling(candidates: Sequence[str]) -> dict[str, str]:
    same_table_name: dict[str, list[str]] = defaultdict(list)
    for name in candidates:
        same_table_name[name.split(".")[-1].lower()].append(name)
    without_schema = {
        table_name: names[0]
        for table_name, names in same_table_name.items()
        if len(names) == 1
    }
    return without_schema | {name.lower(): name for name in candidates}
