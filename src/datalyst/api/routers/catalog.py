from fastapi import APIRouter

from datalyst.api.deps import Admin, CurrentUser, Services
from datalyst.api.schemas import (
    DescriptionUpdate,
    RelationshipCreate,
    RelationshipUpdate,
)
from datalyst.core.exceptions import ConfigurationError
from datalyst.core.models import ColumnRef, Table, TableRef

router = APIRouter(prefix="/api/sources/{source_id}", tags=["catalog"])


@router.get("/tables")
def list_tables(source_id: int, user: CurrentUser, app: Services) -> list[Table]:
    return app.questions.schema(user, source_id).tables


@router.get("/tables/{table:path}")
def get_table(source_id: int, table: str, user: CurrentUser, app: Services) -> dict:
    user.require_source(source_id)
    return app.metastore.catalog.curation(source_id, _ref(app, source_id, table))


# "path": a name can have a slash in it, such as the column "P/E". This one is before
# the next, which would take it for a table.
@router.put("/tables/{table:path}/columns/{column:path}/description", status_code=204)
def describe_column(
    source_id: int,
    table: str,
    column: str,
    body: DescriptionUpdate,
    _: Admin,
    app: Services,
) -> None:
    app.metastore.catalog.set_description(
        source_id, _ref(app, source_id, table), body.description, column
    )


@router.put("/tables/{table:path}/description", status_code=204)
def describe_table(
    source_id: int, table: str, body: DescriptionUpdate, _: Admin, app: Services
) -> None:
    app.metastore.catalog.set_description(
        source_id, _ref(app, source_id, table), body.description
    )


@router.put("/description", status_code=204)
def describe_source(
    source_id: int, body: DescriptionUpdate, _: Admin, app: Services
) -> None:
    text = (body.description or "").strip()
    app.metastore.catalog.describe_source(source_id, text or None)


@router.get("/stale")
def stale_descriptions(source_id: int, _: Admin, app: Services) -> list[dict]:
    return app.metastore.catalog.stale_descriptions(source_id)


@router.get("/relationships")
def list_relationships(source_id: int, user: CurrentUser, app: Services) -> list[dict]:
    user.require_source(source_id)
    return app.metastore.catalog.relationships(source_id)


@router.patch("/relationships/{relationship_id}", status_code=204)
def update_relationship(
    source_id: int,
    relationship_id: int,
    body: RelationshipUpdate,
    _: Admin,
    app: Services,
) -> None:
    app.metastore.catalog.set_relationship_status(
        source_id, relationship_id, body.status
    )


@router.post("/relationships", status_code=201)
def add_relationship(
    source_id: int, body: RelationshipCreate, _: Admin, app: Services
) -> dict:
    child = _column(app, source_id, body.child)
    parent = _column(app, source_id, body.parent)
    if child == parent:
        raise ConfigurationError("Choose two different columns to link.")
    app.metastore.catalog.add_relationship(source_id, child, parent)
    return {"child": body.child, "parent": body.parent, "origin": "human"}


def _ref(app, source_id: int, name: str) -> TableRef:
    if "." not in name:
        source = app.metastore.sources.get(source_id)
        name = f"{app.registry.get(source).default_schema}.{name}"
    return TableRef.parse(name)


def _column(app, source_id: int, name: str) -> ColumnRef:
    # A column can have dots in its name, such as address.city in MongoDB.
    for table in app.metastore.catalog.load_schema(source_id).tables:
        prefix = f"{table.qualified_name}."
        if name.startswith(prefix) and any(
            c.name == name.removeprefix(prefix) for c in table.columns
        ):
            return ColumnRef(table=table.ref, column=name.removeprefix(prefix))
    table, _, column = name.rpartition(".")
    return ColumnRef(table=_ref(app, source_id, table), column=column)
