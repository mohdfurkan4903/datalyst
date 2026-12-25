"""How a CSV file writes its dates and numbers. One file may not tell whether 02/03/2026
is in February or in March; another one of the same series can."""

from typing import Literal, TypedDict

DateOrder = Literal["day first", "month first"]
DecimalMark = Literal["comma", "dot"]


class Writing(TypedDict):
    """How a file was read, and whether the file itself proves that this is right.
    None if it has nothing that could be read in two ways."""

    dates: DateOrder | None
    dates_proven: bool
    numbers: DecimalMark | None
    numbers_proven: bool


class ToldWriting(TypedDict):
    """What is known from elsewhere. It counts where a file proves nothing itself."""

    dates: DateOrder | None
    numbers: DecimalMark | None


NOTHING_TOLD = ToldWriting(dates=None, numbers=None)
EXAMPLES: dict[DateOrder, str] = {
    "day first": "31/12/2026",
    "month first": "12/31/2026",
}
