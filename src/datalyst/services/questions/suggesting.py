from datalyst.core.models import DataSourceInfo, SourceChoice, SourceSuggestion
from datalyst.services.routing import Route

MAX_ALTERNATIVES = 4


def suggest_sources(question: str, route: Route) -> SourceSuggestion:
    """The likeliest sources, to ask the person which one is meant."""
    if not route.matched:
        return SourceSuggestion(
            question=question,
            source=None,
            alternatives=_choices(route.sources[:MAX_ALTERNATIVES]),
        )
    best, *others = route.sources
    if route.likely > 1:
        # Beside a best guess, only others that could be meant too.
        others = others[: route.likely - 1]
    return SourceSuggestion(
        question=question,
        source=source_choice(best),
        alternatives=_choices(others[:MAX_ALTERNATIVES]),
    )


def source_choice(source: DataSourceInfo) -> SourceChoice:
    return SourceChoice(id=source.id, name=source.name, kind=source.kind)


def _choices(sources: list[DataSourceInfo]) -> list[SourceChoice]:
    return [source_choice(source) for source in sources]
