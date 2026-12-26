from fastapi import APIRouter

from datalyst.api.deps import Admin, Services
from datalyst.api.schemas import AdminWords, CheckedSuggestions
from datalyst.core.models import Suggestions

router = APIRouter(prefix="/api/sources/{source_id}/suggestions", tags=["catalog"])


@router.post("")
def suggest(source_id: int, body: AdminWords, _: Admin, app: Services) -> Suggestions:
    """Sorts what an admin says about a source into descriptions, business terms and
    links. Nothing is saved."""
    return app.describing.suggest(source_id, body.text)


@router.post("/save", status_code=204)
def save(source_id: int, body: CheckedSuggestions, admin: Admin, app: Services) -> None:
    """Saves all of them, or none if one can't be saved."""
    checked = Suggestions.model_validate(body.model_dump())
    app.describing.save(source_id, checked, admin.user.email)
