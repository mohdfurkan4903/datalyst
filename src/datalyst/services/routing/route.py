from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from datalyst.core.models import DataSourceInfo
from datalyst.services.routing.model_choice import Pick
from datalyst.services.routing.source_index import RankedSource

# Without the model, the search is sure when the best source matches at least this
# share of the question's words, and the next one scores at most this much of it.
MIN_COVERAGE = 0.5
MAX_RIVAL = 0.6


@dataclass(frozen=True)
class Route:
    """``sources`` are all the person may use, the likeliest first, and ``likely``
    is how many of them have anything to do with the question. ``matched`` is False
    when none seems to hold what is asked for."""

    sources: list[DataSourceInfo] = field(default_factory=list)
    likely: int = 0
    confident: bool = False
    matched: bool = True


def route_without_choice(sources: list[DataSourceInfo]) -> Route:
    """For someone who may use one source, or none."""
    has_source = bool(sources)
    return Route(sources, likely=len(sources), confident=has_source, matched=has_source)


def route_by_search(ranked: Sequence[RankedSource]) -> Route:
    """For when there is no answer from the model."""
    likely = len(_related(ranked))
    return Route(
        [each.source for each in ranked],
        likely=likely,
        confident=_is_clear(ranked),
        matched=likely > 0,
    )


def route_by_unreadable_answer(ranked: Sequence[RankedSource]) -> Route:
    """As by search, but there is no reason to go ahead."""
    return replace(route_by_search(ranked), confident=False)


def route_by_pick(
    pick: Pick, offered: Sequence[RankedSource], ranked: Sequence[RankedSource]
) -> Route:
    by_search = [each.source for each in ranked]
    related = {source.id for source in _related(ranked)}
    if pick.best is None:
        # The model sees only part of each source. When most of the question's
        # words are in one, that is still worth asking the person about.
        return Route(
            by_search,
            likely=len(related),
            matched=ranked[0].coverage > MIN_COVERAGE,
        )
    picked = [offered[place].source for place in [pick.best, *pick.others]]
    picked_ids = {source.id for source in picked}
    not_picked = [source for source in by_search if source.id not in picked_ids]
    return Route(
        [*picked, *not_picked],
        likely=len(picked_ids | related),
        confident=pick.sure and not pick.others,
    )


def _related(ranked: Sequence[RankedSource]) -> list[DataSourceInfo]:
    return [each.source for each in ranked if each.score > 0]


def _is_clear(ranked: Sequence[RankedSource]) -> bool:
    """Whether the search alone is sure of the first one."""
    best, rival = ranked[0], ranked[1]
    return (
        best.score > 0
        and best.coverage >= MIN_COVERAGE
        and rival.score <= best.score * MAX_RIVAL
    )
