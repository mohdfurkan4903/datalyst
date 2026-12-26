from fastapi import APIRouter, Response

from datalyst.api.deps import CurrentUser, Services
from datalyst.api.schemas import ReadAloudRequest
from datalyst.llm.reading_aloud import read_aloud

router = APIRouter()


@router.post("/api/read-aloud", response_class=Response)
def read_text_aloud(body: ReadAloudRequest, user: CurrentUser, app: Services):
    """The text as sound. It isn't kept."""
    sound = read_aloud(app.config.current(), body.text, body.speaker)
    return Response(
        sound, media_type="audio/wav", headers={"Cache-Control": "no-store"}
    )
