def with_change(current: set[int], before: list[int], after: list[int]) -> list[int]:
    """The ids chosen now, with what someone added to and took out of the ids they
    saw before."""
    added, removed = set(after) - set(before), set(before) - set(after)
    return sorted((current | added) - removed)
