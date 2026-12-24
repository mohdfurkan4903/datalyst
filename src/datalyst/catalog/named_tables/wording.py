"""How people write about tables and columns: "the orders table", "use cust_addr"."""

import re

TABLE = r"(?:table|view|collection|sheet)"
COLUMN = r"(?:column|field)"
POINTED_AT = (
    r"(?:use|using|take|refer to|look (?:in|at)|(?:is|are|stored|found|kept|comes?) "
    r"(?:in|from))"
)
_INNER_CAPITAL = re.compile(r"[a-z0-9][A-Z]")


def is_distinctive(name: str) -> bool:
    """Whether the name can't be an ordinary word, as ``net_amt`` and ``netAmt``."""
    return "_" in name.strip("_") or bool(_INNER_CAPITAL.search(name))


def is_mentioned(name: str, text: str) -> bool:
    return name in text and bool(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text))


def is_called_a_table(word: str, text: str) -> bool:
    """ "table x", "the x table", "use x"."""
    return _is_called(word, text, kind=TABLE, before=f"(?:{TABLE}|{POINTED_AT})")


def is_called_a_column(word: str, text: str) -> bool:
    return _is_called(word, text, kind=COLUMN, before=COLUMN)


def _is_called(word: str, text: str, *, kind: str, before: str) -> bool:
    pattern = rf"\b(?:{before} (?:the |our )?{word}|{word} {kind})\b"
    return bool(re.search(pattern, text))


def columns_written_after(table: str, text: str) -> list[str]:
    """ "amount" for the table "ledger" in "ledger.amount"."""
    return re.findall(rf"(?<![\w.]){re.escape(table)}\.(\w+)", text)
