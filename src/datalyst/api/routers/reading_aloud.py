from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from datalyst.api.breaking_off import while_heard
from datalyst.api.deps import CurrentUser, Services
from datalyst.api.schemas import ReadAloudRequest
from datalyst.llm.reading_aloud import read_aloud

router = APIRouter()
# The second is for proxies such as Nginx, which would else collect all of it first.
AT_ONCE = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}


@router.post("/api/read-aloud", response_class=StreamingResponse)
def read_text_aloud(
    body: ReadAloudRequest, request: Request, user: CurrentUser, app: Services
):
    """The text as sound, sent while it is still being read. It isn't kept."""
    parts = read_aloud(app.config.current(), body.text, body.speaker)
    return StreamingResponse(
        while_heard(parts, request), media_type="audio/wav", headers=AT_ONCE
    )
