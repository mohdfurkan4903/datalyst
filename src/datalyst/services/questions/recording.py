from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from opentelemetry.trace import Span

from datalyst import telemetry
from datalyst.core.models import AnalysisResult
from datalyst.llm.usage import Counted, counted
from datalyst.metastore import Metastore
from datalyst.services.questions.status import answer_status

QUESTION = "question"  # what the model calls were for, in the usage table


@dataclass(frozen=True)
class QuestionRecord:
    span: Span
    usage: Counted

    def add_answer(self, answer: AnalysisResult) -> None:
        status = answer_status(answer)
        row_count = answer.result.row_count if answer.result else None
        telemetry.set_attributes(
            self.span,
            **{
                "datalyst.status": status,
                "datalyst.history_id": answer.id,
                "datalyst.conversation_id": answer.conversation_id,
                "datalyst.sql": answer.query,
                "datalyst.attempts": answer.attempts,
                "datalyst.row_count": row_count,
            },
        )
        if status == "error":
            telemetry.fail(self.span, answer.error or "The question failed.")


@contextmanager
def recording(
    metastore: Metastore, user_id: int, source_id: int | None, question: str
) -> Iterator[QuestionRecord]:
    """Traces a question and counts the model calls made for it."""
    with (
        counted(QUESTION, metastore.usage.record, source_id) as usage,
        telemetry.operation(
            telemetry.OPERATION_QUESTION,
            "question",
            user_id=user_id,
            source_id=source_id,
            summary=question,
            **{"datalyst.question": question},
        ) as span,
    ):
        yield QuestionRecord(span, usage)
