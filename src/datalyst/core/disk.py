"""Telling a full disk from a broken file: what fails then is whatever is being
written, and its own error blames that."""

import errno

_FULL = frozenset({errno.ENOSPC, errno.EDQUOT})
# As DuckDB says it: its errors have no number.
_FULL_TEXTS = ("No space left on device", "Disk quota exceeded")


def is_full(error: BaseException | None) -> bool:
    """Whether this error, or one that led to it, says so."""
    while error is not None:
        if isinstance(error, OSError) and error.errno in _FULL:
            return True
        if any(text in str(error) for text in _FULL_TEXTS):
            return True
        error = error.__cause__ or error.__context__
    return False
