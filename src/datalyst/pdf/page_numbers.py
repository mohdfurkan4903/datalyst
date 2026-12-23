import re
from collections.abc import Sequence

from datalyst.core.exceptions import ConfigurationError

PageRange = tuple[int | None, int | None]


def parse_page_range(text: str | None) -> PageRange:
    if not (text or "").strip():
        return None, None
    match = re.fullmatch(r"\s*(\d{1,6})\s*(?:[-–]\s*(\d{1,6})\s*)?", text)
    if match:
        first, last = int(match[1]), int(match[2] or match[1])
        if 1 <= first <= last:
            return first, last
    raise ConfigurationError("Write the pages as 12 or 12-40.")


def pages_are(numbers: Sequence[int]) -> str:
    """Such as "Page 3 is" or "Pages 2-5 and 9 are"."""
    if len(numbers) == 1:
        return f"Page {numbers[0]} is"
    runs: list[list[int]] = []
    for number in numbers:
        if runs and number == runs[-1][-1] + 1:
            runs[-1].append(number)
        else:
            runs.append([number])
    *others, last = [
        f"{run[0]}-{run[-1]}" if len(run) > 1 else str(run[0]) for run in runs
    ]
    listed = f"{', '.join(others)} and {last}" if others else last
    return f"Pages {listed} are"
