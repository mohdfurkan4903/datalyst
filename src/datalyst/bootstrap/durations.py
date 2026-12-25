from datetime import timedelta

LONGEST = timedelta(days=3650)


def limited_duration(**amount: float) -> timedelta:
    """A duration from the settings, at most ten years: dates have an end, and
    adding more than fits would fail every sign-in or stop the worker."""
    try:
        return min(timedelta(**amount), LONGEST)
    except OverflowError:
        return LONGEST
