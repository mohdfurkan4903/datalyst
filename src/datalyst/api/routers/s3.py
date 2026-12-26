"""Data sources that are kept up to date from a bucket on S3 or similar storage.
For admins only: they reach other machines, maybe as this server itself."""

import tempfile
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile
from pydantic import Field, ValidationError

from datalyst.api.audit import about_source, record
from datalyst.api.deps import Admin, AppServices, Services
from datalyst.api.routers.files import files_changed, files_root, received
from datalyst.api.schemas import ExactFields
from datalyst.connectors.s3 import S3Store
from datalyst.connectors.s3.bucket import BucketClient
from datalyst.connectors.s3.readable_files import readable
from datalyst.core.connection import ConnectionSettings, S3Bucket, S3SignIn
from datalyst.core.exceptions import ConfigurationError
from datalyst.core.invalid_values import reason
from datalyst.core.models import DataSourceInfo, LLMDataPolicy
from datalyst.core.names import chosen_name

router = APIRouter(prefix="/api/sources", tags=["s3"])

REFRESH_SECONDS = 900


class BucketSettings(ExactFields):
    bucket: str
    folder: str = ""
    region: str | None = None
    endpoint: str | None = None
    sign_in: S3SignIn = S3SignIn.KEYS
    access_key: str | None = None
    # In a change, left out keeps the stored one.
    secret_key: str | None = None


class S3Create(BucketSettings):
    name: str = Field(max_length=200)
    llm_data_policy: LLMDataPolicy = LLMDataPolicy.ROWS
    open_to_all: bool = True


def s3_store(source_id: int, user: Admin, app: Services) -> S3Store:
    if app.metastore.sources.get(source_id).kind != S3Store.scheme:
        raise ConfigurationError("This source is not made from a bucket.")
    url = app.metastore.sources.connection_url(source_id)
    return S3Store.from_url(files_root(app), url)


Store = Annotated[S3Store, Depends(s3_store)]


@router.post("/s3", status_code=201)
def create_s3_source(body: S3Create, user: Admin, app: Services) -> DataSourceInfo:
    """A source with the files of a bucket. The sign-in is tried first. The files are
    fetched in the background, and looked at again every 15 minutes."""
    name = chosen_name(body.name)
    bucket = _checked(body)
    store = S3Store.create(files_root(app))
    try:
        source = app.metastore.sources.create(
            name,
            store.scheme,
            ConnectionSettings(url=store.url, s3=bucket),
            llm_data_policy=body.llm_data_policy,
            sync_interval_seconds=REFRESH_SECONDS,
            owner_id=user.user.id,
            open_to_all=body.open_to_all,
        )
        record(app, user.user, "Added a source", source.name, about_source(source))
        return source
    except BaseException:
        store.destroy()
        raise


@router.get("/{source_id}/s3")
def get_bucket(source_id: int, store: Store, app: Services) -> dict[str, Any]:
    bucket = _stored(app, source_id)
    shown = bucket.model_dump(mode="json", exclude={"secret_key"})
    return {**shown, **store.about(bucket)}


@router.put("/{source_id}/s3")
def change_bucket(
    source_id: int, body: BucketSettings, store: Store, admin: Admin, app: Services
) -> dict[str, Any]:
    """Another bucket, folder or sign-in. It is tried before anything changes."""
    old = _stored(app, source_id)
    if body.secret_key is None:
        # Not for another server: whoever runs that must not get to see it used.
        if ((body.endpoint or "").rstrip("/") or None) != old.endpoint:
            raise ConfigurationError("Enter the secret key for the new storage.")
        body = body.model_copy(update={"secret_key": old.secret_key})
    connection = ConnectionSettings(url=store.url, s3=_checked(body))
    app.metastore.sources.set_connection(source_id, connection)
    app.registry.forget(source_id)
    app.metastore.sources.request_check(source_id)
    name = app.metastore.sources.get(source_id).name
    record(app, admin.user, "Changed a source", name, "the bucket it reads")
    return get_bucket(source_id, store, app)


@router.get("/{source_id}/s3/pdf")
def bucket_pdf(source_id: int, key: str, store: Store, app: Services) -> Response:
    """A PDF of the bucket, to check its tables."""
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "file.pdf"
        limit = app.config.current().files_max_upload_mb * 1024 * 1024
        store.pdf(_stored(app, source_id), key, path, limit)
        content = path.read_bytes()
    return Response(content, media_type="application/pdf")


@router.post("/{source_id}/s3/pdf", status_code=201)
def add_bucket_pdf(
    source_id: int,
    store: Store,
    app: Services,
    key: Annotated[str, Form()],
    version: Annotated[str, Form()],
    file: Annotated[UploadFile, File()],
) -> dict[str, Any]:
    """The approved tables of a PDF, in the form that ``POST /api/pdf/tables`` gives,
    and the version of the PDF they are from."""
    with received(app, file) as (path, _):
        store.add_checked(key, version, path, _stored(app, source_id).bucket)
    files_changed(app, source_id)
    return get_bucket(source_id, store, app)


def _checked(body: BucketSettings) -> S3Bucket:
    try:
        bucket = S3Bucket(**body.model_dump(include=set(S3Bucket.model_fields)))
    except ValidationError as e:
        problem = e.errors()[0]
        text = reason(problem)
        if problem["loc"]:
            text = f"Check the {problem['loc'][0]}: {text}"
        raise ConfigurationError(text) from None
    with BucketClient(bucket) as client:
        if not readable(client.files()):
            raise ConfigurationError(
                "There are no CSV, Excel, Parquet or PDF files here. Check the bucket "
                "and the folder."
            )
    return bucket


def _stored(app: AppServices, source_id: int) -> S3Bucket:
    bucket = app.metastore.sources.connection(source_id).s3
    if bucket is None:
        raise ConfigurationError("This source is not made from a bucket.")
    return bucket
