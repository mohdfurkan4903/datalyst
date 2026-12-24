import re

import pandas as pd

_MOMENT = re.compile(
    r"(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(?:\.\d+)?(Z|[+-]\d{2}:?\d{2})?"
)


def readable_times(frame: pd.DataFrame) -> pd.DataFrame:
    """Times as people read them: without the T and fractions of a second, and
    only the day where every time is midnight. The CSV keeps them as they are."""
    shown = frame.copy()
    for name in frame.columns:
        if times := _times_in(frame[name]):
            only_days = all(t[2] == "00:00:00" and not t[3] for t in times.values())
            shown[name] = [
                _written(times[value], only_days) if isinstance(value, str) else value
                for value in frame[name]
            ]
    return shown


def _times_in(values: pd.Series) -> dict[str, re.Match]:
    """Each text of a column of times, read as one; empty for any other column."""
    texts = {value for value in values if isinstance(value, str)}
    times = {text: _MOMENT.fullmatch(text) for text in texts}
    return times if all(times.values()) else {}


def _written(time: re.Match, only_day: bool) -> str:
    day, clock, offset = time.groups()
    return day if only_day else f"{day} {clock}{_zone(offset)}"


def _zone(offset: str | None) -> str:
    if not offset:
        return ""
    return " UTC" if offset in ("Z", "+00:00", "+0000") else f" {offset}"
