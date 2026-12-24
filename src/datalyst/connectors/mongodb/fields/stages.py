from collections.abc import Iterator
from typing import Any


def every_stage(pipeline: Any) -> Iterator[tuple[str, Any]]:
    """The name and options of every stage, those of inner pipelines included."""
    if not isinstance(pipeline, list):
        return
    for stage in pipeline:
        [(name, options)] = stage.items()
        yield name, options
        if name == "$facet":
            for inner_pipeline in options.values():
                yield from every_stage(inner_pipeline)
        elif isinstance(options, dict) and "pipeline" in options:
            yield from every_stage(options["pipeline"])


def is_plain_join(stage: str, options: Any) -> bool:
    """A $lookup that gives the other collection's documents as they are."""
    return (
        stage == "$lookup"
        and "pipeline" not in options
        and isinstance(options.get("as"), str)
        and "." not in options["as"]
        and isinstance(options.get("from"), str)
    )


def replaces_the_document(pipeline: Any) -> bool:
    """Whether a part of the document becomes the document itself, so that inner
    fields move to the top."""
    return any(
        stage in ("$replaceRoot", "$replaceWith") for stage, _ in every_stage(pipeline)
    )


def only_shows_or_hides(projected: Any) -> bool:
    """Whether a $project value is a switch (1, 0, true) and not an expression."""
    return isinstance(projected, bool | int | float)
