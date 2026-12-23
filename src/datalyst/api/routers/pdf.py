from functools import partial
from typing import Annotated

from fastapi import APIRouter, File, Form, Response, UploadFile
from pydantic import BaseModel

from datalyst.api.deps import CurrentUser, Services
from datalyst.api.routers.files import received, require_uploads
from datalyst.core.models import LLMDataPolicy
from datalyst.llm import create_chat_model
from datalyst.llm.usage import counted
from datalyst.pdf.ai_model.picture_reading import read_picture
from datalyst.pdf.reader import SCANS_OFF, page_picture, read_pdf

router = APIRouter(prefix="/api/pdf", tags=["files"])


class PdfTable(BaseModel):
    name: str
    title: str
    pages: list[int]
    columns: list[str]
    rows: list[list[str]]
    about: str
    scanned: bool
    doubts: list[str]


class PdfReading(BaseModel):
    page_count: int
    tables: list[PdfTable]
    notes: list[str]
    # Pages scanned the wrong way round: how far to turn them clockwise, in degrees.
    turns: dict[int, int] = {}


# A picture of a page shows its rows.
KEPT_FROM_MODEL = (
    "They were not read, because rows of this data may not be sent to the AI model."
)

Password = Annotated[str | None, Form(max_length=500)]


@router.post("/tables")
def pdf_tables(
    user: CurrentUser,
    app: Services,
    file: Annotated[UploadFile, File()],
    password: Password = None,
    pages: Annotated[str | None, Form(max_length=20)] = None,
    llm_data_policy: Annotated[LLMDataPolicy, Form()] = LLMDataPolicy.ROWS,
) -> PdfReading:
    """The tables in a PDF, for a person to check. Nothing is stored: the approved
    ones are uploaded as a ``.pdf.json`` file, like any other file. Scanned pages are
    read on this server. They go to the AI model only if an admin allows it and the
    policy lets it see rows."""
    require_uploads(app, user)
    settings = app.config.current()
    reader, why_not = None, SCANS_OFF
    if settings.files_read_scans:
        if llm_data_policy is LLMDataPolicy.ROWS:
            reader = partial(read_picture, create_chat_model(settings))
        else:
            why_not = KEPT_FROM_MODEL
    with (
        received(app, file) as (path, filename),
        counted("read_scan", app.metastore.usage.record),
    ):
        found = read_pdf(path, filename, password, pages, reader, why_not)
    return PdfReading(
        page_count=found.page_count,
        tables=[PdfTable(**t.as_dict()) for t in found.tables],
        notes=found.notes,
        turns=found.turns,
    )


@router.post("/page", response_class=Response)
def pdf_page(
    user: CurrentUser,
    app: Services,
    file: Annotated[UploadFile, File()],
    page: Annotated[int, Form(ge=1)] = 1,
    password: Password = None,
) -> Response:
    """One page as a JPEG, to compare a table with."""
    require_uploads(app, user)
    with received(app, file) as (path, filename):
        picture = page_picture(path, filename, page, password)
    return Response(picture, media_type="image/jpeg")
