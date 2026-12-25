import json

from datalyst.core.models import AnalysisResult

PREVIEW_ROWS = 3
PREVIEW_CHARS = 300


def preview_of(answer: AnalysisResult) -> str | None:
    """The first few rows, compactly, for the assistant to refer back to."""
    result = answer.result
    if not answer.success or result is None or not result.rows:
        return None
    rows = result.model_dump(mode="json")["rows"][:PREVIEW_ROWS]
    text = f"columns {result.columns}: {json.dumps(rows, default=str)}"
    return text[:PREVIEW_CHARS]
