from fastapi import APIRouter

from datalyst.api.audit import added_and_removed, differences, emails, named, record
from datalyst.api.deps import Admin, Services
from datalyst.api.schemas import GroupCreate, GroupUpdate
from datalyst.core.models import Group
from datalyst.core.names import group_name

router = APIRouter(prefix="/api/groups", tags=["groups"])


@router.get("")
def list_groups(_: Admin, app: Services) -> list[Group]:
    return app.metastore.groups.all()


@router.post("", status_code=201)
def create_group(body: GroupCreate, admin: Admin, app: Services) -> Group:
    group = app.metastore.groups.create(group_name(body.name), body.user_ids)
    people = named(group.user_ids, emails(app))
    record(app, admin.user, "Added a group", group.name, people)
    return group


@router.patch("/{group_id}")
def update_group(
    group_id: int, body: GroupUpdate, admin: Admin, app: Services
) -> Group:
    before = app.metastore.groups.get(group_id)
    name = None if body.name is None else group_name(body.name)
    group = app.metastore.groups.update(
        group_id, name, body.user_ids, body.known_user_ids
    )
    changes = [
        differences(before, group, {"name": "name"}),
        added_and_removed(before.user_ids, group.user_ids, emails(app)),
    ]
    if any(changes):
        details = "; ".join(filter(None, changes))
        record(app, admin.user, "Changed a group", before.name, details)
    return group


@router.delete("/{group_id}", status_code=204)
def delete_group(group_id: int, admin: Admin, app: Services) -> None:
    """Its members lose the access they had only through the group."""
    group = app.metastore.groups.get(group_id)
    app.metastore.groups.delete(group_id)
    record(app, admin.user, "Deleted a group", group.name)
