import re
from collections.abc import Iterator

from datalyst.connectors.files.names import table_name

# What Google calls a new tab, in the languages people use most.
_UNNAMED = re.compile(
    r"(sheet|hoja|feuille|tabellenblatt|tabelle|foglio|página|pagina|blad|arkusz|лист"
    r"|sayfa|trang tính|시트|シート|工作表|शीट|पत्रक|ورقة)\s*\d+",
    re.IGNORECASE,
)
MOST_NUMBERED_NAMES = 1000


def tab_names(title: str, tabs: list[str], taken: set[str]) -> list[str]:
    """Names that stay the same when tabs are added or removed: the tab's, or the
    spreadsheet's for a tab that was never given one."""
    names: list[str] = []
    for tab in tabs:
        # The suffix keeps a dot in a name from looking like one.
        possible = (table_name(f"{text}.xlsx") for text in _possible_names(title, tab))
        names.append(
            next(name for name in possible if name not in taken and name not in names)
        )
    return names


def _possible_names(title: str, tab: str) -> Iterator[str]:
    """The best first."""
    if not _UNNAMED.fullmatch(tab.strip()):
        yield tab
    elif re.sub(r"\D", "", tab) == "1":
        yield title
    yield f"{title} {tab}"
    for number in range(2, MOST_NUMBERED_NAMES):
        yield f"{title} {tab} {number}"
