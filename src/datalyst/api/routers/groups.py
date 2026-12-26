from fastapi import APIRouter

from datalyst.api.deps import Admin, Services
from datalyst.api.schemas import GroupCreate, GroupUpdate
from datalyst.core.models import Group
from datalyst.core.names import group_name

router = APIRouter(prefix="/api/groups", tags=["groups"])


@router.get("")
def list_groups(_: Admin, app: Services) -> list[Group]:
    return app.metastore.groups.all()


@router.post("", status_code=201)
def create_group(body: GroupCreate, _: Admin, app: Services) -> Group:
    return app.metastore.groups.create(group_name(body.name), body.user_ids)


@router.patch("/{group_id}")
def update_group(group_id: int, body: GroupUpdate, _: Admin, app: Services) -> Group:
    name = None if body.name is None else group_name(body.name)
    return app.metastore.groups.update(
        group_id, name, body.user_ids, body.known_user_ids
    )


@router.delete("/{group_id}", status_code=204)
def delete_group(group_id: int, _: Admin, app: Services) -> None:
    """Its members lose the access they had only through the group."""
    app.metastore.groups.delete(group_id)
