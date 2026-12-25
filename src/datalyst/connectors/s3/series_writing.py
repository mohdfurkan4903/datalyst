"""Files of a series are written alike. What one of them proves about its dates and
numbers holds for those that prove nothing."""

from collections.abc import Sequence

from datalyst.connectors.files.writing import EXAMPLES, ToldWriting
from datalyst.connectors.s3.tables import Group, Part


def files_to_read_again(groups: Sequence[Group]) -> dict[str, ToldWriting]:
    """Those that were read in another way than the rest of their series proves, with
    what to tell about them."""
    again = {}
    for series in groups:
        told = _proven_by(series.parts)
        for part in series.parts:
            # Not a second time: nothing more would come of it.
            if _is_read_otherwise(part, told) and part.told != told:
                again[part.key] = told
    return again


def note_unclear_dates(series: Group) -> str:
    """Empty if the files prove how their dates are written."""
    orders = {
        part.writing["dates"]
        for part in series.parts
        if part.writing and part.writing["dates"] and not part.writing["dates_proven"]
    }
    if not orders or _proven_by(series.parts)["dates"]:
        return ""
    read_as = " or ".join(f"{order} ({EXAMPLES[order]})" for order in sorted(orders))
    return (
        "The files don't show whether the day or the month comes first in their dates. "
        f"They were read as {read_as}."
    )


def _proven_by(parts: Sequence[Part]) -> ToldWriting:
    """None where they prove nothing, or not the same."""
    known = [part.writing for part in parts if part.writing]
    dates = {writing["dates"] for writing in known if writing["dates_proven"]}
    numbers = {writing["numbers"] for writing in known if writing["numbers_proven"]}
    # What a file proved still holds when that file is gone.
    dates = dates or {part.told["dates"] for part in parts} - {None}
    numbers = numbers or {part.told["numbers"] for part in parts} - {None}
    return ToldWriting(
        dates=dates.pop() if len(dates) == 1 else None,
        numbers=numbers.pop() if len(numbers) == 1 else None,
    )


def _is_read_otherwise(part: Part, told: ToldWriting) -> bool:
    writing = part.writing
    if writing is None:
        return False
    return (
        told["dates"] is not None and writing["dates"] not in (None, told["dates"])
    ) or (
        told["numbers"] is not None
        and writing["numbers"] not in (None, told["numbers"])
    )
