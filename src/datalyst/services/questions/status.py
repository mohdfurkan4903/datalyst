from datalyst.core.models import AnalysisResult
from datalyst.metastore.repositories.history import status_of


def answer_status(result: AnalysisResult) -> str:
    """success, declined or error; noted for an instruction about later questions
    of the chat; or remembered for one saved to long-term memory only."""
    if not result.noted and result.result is None and result.error is None:
        return "remembered"
    return status_of(result)
