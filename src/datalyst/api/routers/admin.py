from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Query

from datalyst.api.audit import differences, record
from datalyst.api.deps import Admin, Services
from datalyst.api.routers.files import delete_files
from datalyst.api.schemas import UserCreate, UserUpdate
from datalyst.connectors import UPLOAD_KINDS
from datalyst.core.exceptions import ConfigurationError
from datalyst.core.models import Role, User
from datalyst.security import hash_password

router = APIRouter(prefix="/api", tags=["admin"])

USER_FIELDS = {
    "email": "email",
    "name": "name",
    "role": "role",
    "active": "can sign in",
}


@router.get("/users")
def list_users(_: Admin, app: Services) -> list[User]:
    return app.metastore.users.all()


@router.post("/users", status_code=201)
def create_user(body: UserCreate, admin: Admin, app: Services) -> User:
    user = app.auth.create_user(body.email, body.password, body.name, body.role)
    record(app, admin.user, "Added a person", user.email, f"role: {user.role}")
    return user


@router.patch("/users/{user_id}")
def update_user(user_id: int, body: UserUpdate, admin: Admin, app: Services) -> User:
    target = app.metastore.users.get(user_id)
    if target.id == admin.user.id and (
        body.active is False or body.role == Role.ANALYST
    ):
        raise ConfigurationError(
            "You cannot block yourself or remove your own admin role."
        )
    # Before anything is changed: a password that is too short changes nothing.
    password_hash = None if body.password is None else hash_password(body.password)
    updated = app.metastore.users.update(
        user_id,
        email=body.email,
        name=body.name,
        role=body.role,
        active=body.active,
    )
    if changes := differences(target, updated, USER_FIELDS):
        record(app, admin.user, "Changed a person", target.email, changes)
    if password_hash is None:
        return updated
    app.metastore.users.set_password(user_id, password_hash)
    record(app, admin.user, "Set a new password", target.email)
    return app.metastore.users.get(user_id)


@router.delete("/users/{user_id}", status_code=204)
def delete_user(user_id: int, admin: Admin, app: Services) -> None:
    target = app.metastore.users.get(user_id)
    if target.id == admin.user.id:
        raise ConfigurationError("You cannot delete your own account.")
    uploads = app.metastore.sources.owned_by(user_id, UPLOAD_KINDS)
    # First, as it can be refused.
    app.metastore.users.delete(user_id)
    record(app, admin.user, "Deleted a person", target.email)
    # Their private uploads go with them; sources shared with others stay.
    for source in uploads:
        if not source.open_to_all:
            app.registry.forget(source.id)
            delete_files(app, source.id)
            app.metastore.sources.delete(source.id)


@router.get("/usage")
def usage(
    _: Admin,
    app: Services,
    source_id: int | None = None,
    days: Annotated[int, Query(ge=1, le=36_500)] = 30,
) -> list[dict]:
    return app.metastore.usage.summary(source_id, timedelta(days=days))
