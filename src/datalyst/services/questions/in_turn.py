from itertools import chain, zip_longest


def in_turn[T](lists: list[list[T]]) -> list[T]:
    """The first of each list, then the second of each, and so on."""
    rounds = zip_longest(*lists)
    return [item for item in chain.from_iterable(rounds) if item is not None]
