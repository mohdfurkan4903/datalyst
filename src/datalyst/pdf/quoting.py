from collections.abc import Sequence


def quoted(
    values: Sequence[str],
    most: int,
    longest: int | None = None,
    if_more: str = " and more",
) -> str:
    """Such as: "1", "2" and more."""
    distinct_values = dict.fromkeys(values[:most])
    shown = ", ".join(f'"{value[:longest]}"' for value in distinct_values)
    return shown + (if_more if len(values) > most else "")
