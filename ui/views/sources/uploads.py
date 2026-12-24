"""The kinds of source people make themselves. Every other kind is a database that
an admin connected."""

from collections.abc import Callable
from typing import NamedTuple

from ui.views import s3, sheets
from ui.views.sources.database_file import show_database_file
from ui.views.sources.uploaded_files import show_uploaded_files


class UploadKind(NamedTuple):
    name: str
    show_panel: Callable[[dict], None]


UPLOAD_KINDS = {
    "files": UploadKind("Uploaded files", show_uploaded_files),
    "sqlite-upload": UploadKind("Uploaded SQLite database", show_database_file),
    sheets.KIND: UploadKind("Google Sheets", sheets.panel),
    s3.KIND: UploadKind("S3 bucket", s3.panel),
}


def is_upload(source: dict) -> bool:
    return source["kind"] in UPLOAD_KINDS


def kind_name(source: dict) -> str:
    return UPLOAD_KINDS[source["kind"]].name if is_upload(source) else "Database"


def upload_panel(source: dict) -> None:
    """What was uploaded or connected, and how to change it."""
    UPLOAD_KINDS[source["kind"]].show_panel(source)
