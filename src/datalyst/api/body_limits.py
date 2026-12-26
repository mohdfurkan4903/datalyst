"""How large a request may be."""

from fastapi import Request

from datalyst.api.routers.files import MAX_FILES_PER_ATTACH

JSON_BODY_LIMIT = 2 * 1024 * 1024
# Open to anyone, and never more than a few short fields.
OAUTH_BODY_LIMIT = 64 * 1024


def body_limit_of(request: Request) -> int:
    if request.url.path.startswith("/oauth/"):
        return OAUTH_BODY_LIMIT
    if not request.headers.get("content-type", "").startswith("multipart/"):
        return JSON_BODY_LIMIT
    settings = request.app.state.services.config.current()
    per_file = settings.files_max_upload_mb * 1024 * 1024
    return per_file * MAX_FILES_PER_ATTACH + JSON_BODY_LIMIT


def as_size(limit: int) -> str:
    kb = limit // 1024
    return f"{kb // 1024} MB" if kb >= 1024 else f"{kb} KB"
