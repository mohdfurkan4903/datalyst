from datetime import date, datetime, time, timedelta
from typing import Any

ERROR_VALUES = frozenset(
    {
        "#N/A",
        "#DIV/0!",
        "#REF!",
        "#VALUE!",
        "#NAME?",
        "#NUM!",
        "#NULL!",
        "#SPILL!",
        # Google Sheets
        "#ERROR!",
        "Loading...",
    }
)


def clean_value(value: Any) -> Any:
    """None for a blank cell and for an error."""
    if isinstance(value, str):
        text = value.strip()
        return None if not text or text in ERROR_VALUES else text
    if isinstance(value, timedelta):
        return _duration(value)
    return value


def title_text(value: Any) -> str:
    """A cell as the title of a column; empty for a blank cell."""
    cleaned = clean_value(value)
    return "" if cleaned is None else str(cleaned).strip()


def csv_text(value: Any, sql_type: str) -> str:
    """A clean value as the text DuckDB will read back as ``sql_type``."""
    if value is None:
        return ""
    match sql_type:
        case "BOOLEAN":
            return "true" if value else "false"
        case "BIGINT":
            return str(value)
        case "DOUBLE":
            return repr(float(value))
        case "DATE":
            day = value.date() if isinstance(value, datetime) else value
            return day.isoformat()
        case "TIMESTAMP":
            return _moment(value).isoformat(sep=" ")
        case "TIME":
            return value.isoformat()
        case _:
            return _plain_text(value)


def _duration(value: timedelta) -> str:
    seconds = int(value.total_seconds())
    sign = "-" if seconds < 0 else ""
    hours, rest = divmod(abs(seconds), 3600)
    return f"{sign}{hours}:{rest // 60:02d}:{rest % 60:02d}"


def _moment(value: date) -> datetime:
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    return datetime.combine(value, time(0))


def _plain_text(value: Any) -> str:
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else repr(value)
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, date | time):
        return value.isoformat()
    return str(value)
