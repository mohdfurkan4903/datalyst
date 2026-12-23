import re

from datalyst.connectors.files.importer import table_name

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
        unnamed = _UNNAMED.fullmatch(tab.strip())
        first = unnamed and re.sub(r"\D", "", tab) == "1"
        choices = [title] if first else [f"{title} {tab}"] if unnamed else [tab]
        choices += [f"{title} {tab}", *(f"{title} {tab} {n}" for n in range(2, 1000))]
        # The suffix keeps a dot in a name from looking like one.
        found = (table_name(f"{choice}.xlsx") for choice in choices)
        names.append(next(n for n in found if n not in taken and n not in names))
    return names
