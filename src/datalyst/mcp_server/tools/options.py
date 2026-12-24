"""What several tools have in common in how they present themselves. AI models
read these descriptions."""

from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field

SAFE_TO_REPEAT = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)

LONGEST_SOURCE_NAME = 200

SourceOption = Annotated[
    str | None,
    Field(
        description="Name or id from list_sources; optional if you have one.",
        max_length=LONGEST_SOURCE_NAME,
    ),
]
MaxRowsOption = Annotated[
    int | None,
    Field(ge=1, le=10_000, description="Most rows to return."),
]
