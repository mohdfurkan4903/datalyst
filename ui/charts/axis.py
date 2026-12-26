import pandas as pd

from ui.charts.choice import ChartSpec
from ui.charts.columns import looks_temporal, moment
from ui.charts.labels import short_name, without_tags

MOST_YEARS_NAMED = 12


def place_on_axis(frame: pd.DataFrame, spec: ChartSpec) -> tuple[pd.DataFrame, dict]:
    """The rows as they go along the chart, and how its axis is labelled."""
    frame = frame.copy()
    if spec.color:
        frame[spec.color] = frame[spec.color].map(_label)
    if spec.kind == "bar" and not _is_time(frame, spec.x):
        return _by_label(frame, spec.x)
    return _by_time(frame, spec.x)


def _is_time(frame: pd.DataFrame, x: str) -> bool:
    known = frame[x].dropna()
    if pd.api.types.is_float_dtype(known) and (known % 1 == 0).all():
        known = known.astype(int)  # whole numbers with a gap
    return looks_temporal(x, known.tolist())


def _label(value) -> str:
    # A row without a name would silently be left out.
    return "(empty)" if pd.isna(value) else without_tags(str(value))


def _by_label(frame: pd.DataFrame, x: str) -> tuple[pd.DataFrame, dict]:
    frame[x] = frame[x].map(_label)
    places = list(dict.fromkeys(frame[x]))
    return frame, {
        # Shop "101" is a name, not a number.
        "type": "category",
        "tickvals": places,
        # Long names would leave no room.
        "ticktext": [short_name(place) for place in places],
    }


def _by_time(frame: pd.DataFrame, x: str) -> tuple[pd.DataFrame, dict]:
    """In time order, whatever order the rows came in."""
    frame[x] = frame[x].map(moment)
    frame = frame.dropna(subset=[x]).sort_values(x, kind="stable")
    if frame.empty or not frame[x].str.fullmatch(r"\d{4}").all():
        return frame, {}
    years = frame[x] = frame[x].astype(int)
    # Whole years only: no 2,024.5 between two.
    return frame, {"tickformat": "d", "dtick": _years_apart(years)}


def _years_apart(years: pd.Series) -> int:
    span = int(years.max() - years.min())
    rounded_up = -(-span // MOST_YEARS_NAMED)
    return max(1, rounded_up)
