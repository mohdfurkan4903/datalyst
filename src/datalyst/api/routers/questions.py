from typing import Annotated

from fastapi import APIRouter, File, Query, UploadFile
from pydantic import Field

from datalyst.api.deps import Admin, CurrentUser, Services
from datalyst.api.routers.knowledge import save_example
from datalyst.api.schemas import (
    AskAnywhereRequest,
    AskRequest,
    Feedback,
    QueryRequest,
)
from datalyst.core.exceptions import ConfigurationError, NotFoundError
from datalyst.core.models import (
    AnalysisResult,
    HistoryEntry,
    QueryResult,
    RoutedAnswer,
    SourceExample,
    SourceSuggestion,
    VerifiedQuery,
)
from datalyst.llm.speech import MAX_AUDIO_BYTES

router = APIRouter(tags=["questions"])


@router.post("/api/sources/{source_id}/ask")
def ask(
    source_id: int, body: AskRequest, user: CurrentUser, app: Services
) -> AnalysisResult:
    return app.questions.ask(
        user, source_id, body.question.strip(), body.conversation_id
    )


@router.post("/api/ask")
def ask_anywhere(
    body: AskAnywhereRequest, user: CurrentUser, app: Services
) -> Annotated[RoutedAnswer | SourceSuggestion, Field(discriminator="type")]:
    """Ask without choosing a source. ``type`` is ``answer``, or ``suggestion`` when
    it isn't clear which source to use: then nothing was run."""
    return app.questions.ask_anywhere(
        user, body.question, body.source_id, body.conversation_id
    )


@router.get("/api/examples")
def examples(
    user: CurrentUser, app: Services, limit: Annotated[int, Query(ge=1, le=50)] = 10
) -> list[SourceExample]:
    return app.questions.examples_anywhere(user, limit)


@router.post("/api/transcribe")
def transcribe_anywhere(
    user: CurrentUser, app: Services, audio: Annotated[UploadFile, File()]
) -> dict[str, str]:
    """As for one source, when none is chosen yet."""
    recording = audio.file.read(MAX_AUDIO_BYTES + 1)
    text = app.questions.transcribe_anywhere(user, recording, audio.filename or "")
    return {"text": text}


@router.post("/api/sources/{source_id}/transcribe")
def transcribe(
    source_id: int,
    user: CurrentUser,
    app: Services,
    audio: Annotated[UploadFile, File()],
) -> dict[str, str]:
    """What was said in a recording, to ask as a question. It isn't kept."""
    recording = audio.file.read(MAX_AUDIO_BYTES + 1)
    text = app.questions.transcribe(user, source_id, recording, audio.filename or "")
    return {"text": text}


@router.post("/api/sources/{source_id}/query")
def query(
    source_id: int, body: QueryRequest, user: CurrentUser, app: Services
) -> QueryResult:
    return app.questions.run_sql(user, source_id, body.sql)


@router.get("/api/history")
def history(
    user: CurrentUser,
    app: Services,
    source_id: int | None = None,
    user_id: int | None = None,
    everyone: bool = False,
    limit: Annotated[int, Query(ge=1)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[HistoryEntry]:
    if (everyone or user_id is not None) and not user.is_admin:
        user.require_admin()
    owner = (
        None if everyone else (user_id if user.is_admin and user_id else user.user.id)
    )
    return app.metastore.history.list(
        user_id=owner, source_id=source_id, limit=min(limit, 200), offset=offset
    )


@router.get("/api/history/{entry_id}")
def history_entry(entry_id: int, user: CurrentUser, app: Services) -> HistoryEntry:
    return _own_entry(app, user, entry_id)


@router.post("/api/history/{entry_id}/feedback", status_code=204)
def feedback(entry_id: int, body: Feedback, user: CurrentUser, app: Services) -> None:
    """What isn't sent stays as it is; null removes it."""
    entry = _own_entry(app, user, entry_id)
    given = {"value": entry.feedback, "note": entry.feedback_note}
    given |= body.model_dump(exclude_unset=True)
    app.metastore.history.set_feedback(entry_id, given["value"], given["note"])


@router.post("/api/history/{entry_id}/promote", status_code=201)
def promote(entry_id: int, admin: Admin, app: Services) -> VerifiedQuery:
    entry = app.metastore.history.get(entry_id)
    if entry.status != "success" or not entry.sql or entry.source_id is None:
        raise ConfigurationError("Only successful answers can become examples.")
    return save_example(
        app, admin.user.email, entry.source_id, entry.question, entry.sql
    )


def _own_entry(app, user, entry_id: int) -> HistoryEntry:
    entry = app.metastore.history.get(entry_id)
    if entry.user_id != user.user.id and not user.is_admin:
        raise NotFoundError(f"History entry {entry_id} does not exist.")
    return entry
