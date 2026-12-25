import re
from collections.abc import Iterator
from itertools import count

from datalyst.connectors.files.names import numbered_table_name, table_name

# What Google calls a new tab, in the languages people use most.
_UNNAMED = re.compile(
    r"(sheet|hoja|feuille|tabellenblatt|tabelle|foglio|página|pagina|blad|arkusz|лист"
    r"|sayfa|trang tính|시트|シート|工作表|शीट|पत्रक|ورقة)\s*\d+",
    re.IGNORECASE,
)


def tab_names(title: str, tabs: list[str], taken: set[str]) -> list[str]:
    """Names that stay the same when tabs are added or removed: the tab's, or the
    spreadsheet's for a tab that was never given one."""
    names: list[str] = []
    for tab in tabs:
        possible = _possible_names(title, tab)
        names.append(
            next(name for name in possible if name not in taken and name not in names)
        )
    return names


def _possible_names(title: str, tab: str) -> Iterator[str]:
    """The best first."""
    if not _UNNAMED.fullmatch(tab.strip()):
        yield _table_name(tab)
    elif re.sub(r"\D", "", tab) == "1":
        yield _table_name(title)
    full_name = _table_name(f"{title} {tab}")
    yield full_name
    for number in count(2):
        yield numbered_table_name(full_name, number)


def _table_name(text: str) -> str:
    # The suffix keeps a dot in the text from looking like one.
    return table_name(f"{text}.xlsx")
