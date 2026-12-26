from typing import Any

from datalyst.core.models import (
    AnalysisResult,
    RoutedAnswer,
    SourceChoice,
    SourceSuggestion,
)
from datalyst.mcp_server.result_rows import describe_rows
from datalyst.services.questions import answer_status


def describe_answer(asked: RoutedAnswer, most_rows: int) -> dict[str, Any]:
    answer = asked.answer
    status = answer_status(answer)
    described: dict[str, Any] = {
        "status": status,
        "source": asked.source.name,
        "question": answer.question,
        "interpreted_as": answer.rewritten_question,
        "sql": answer.query,
        "tables": answer.tables,
        "conversation_id": answer.conversation_id,
        "history_id": answer.id,
        "trace_id": answer.trace_id,
    }
    if answer.text:
        described["answer"] = answer.text
    if answer.memory_notes:
        described["remembered"] = answer.memory_notes
    if status == "noted":
        described["noted"] = (
            "This instruction applies to later questions of this chat. Pass the "
            "same conversation_id when you ask them."
        )
    if status == "declined":
        described["declined"] = (answer.error or "").removeprefix("Declined:").strip()
    if answer.result is not None:
        described.update(describe_rows(answer.result, most_rows))
    return described


def describe_failure(answer: AnalysisResult) -> str:
    lines = [f"Datalyst could not answer: {answer.error or 'unknown error'}"]
    if answer.query:
        lines.append(f"Last SQL tried: {answer.query}")
    if answer.trace_id:
        lines.append(f"Trace id: {answer.trace_id}")
    return "\n".join(lines)


def describe_suggestion(suggestion: SourceSuggestion) -> dict[str, Any]:
    best = suggestion.source
    if best:
        advice = (
            f'Nothing was run. "{best.name}" looks like the right data source, but it '
            "isn't certain. Ask the user to confirm it or pick another"
        )
    else:
        advice = (
            "Nothing was run: no data source clearly holds this. Ask the user "
            "which one they mean (list_sources shows them all)"
        )
    return {
        "status": "choose_source",
        "question": suggestion.question,
        "recommended": _id_and_name(best) if best else None,
        "alternatives": [_id_and_name(choice) for choice in suggestion.alternatives],
        "next": f"{advice}, then call ask again with the same question and that "
        "source.",
    }


def _id_and_name(choice: SourceChoice) -> dict[str, Any]:
    return {"id": choice.id, "name": choice.name}
