"""Keeps who changed what, for the Changes list under Activity."""

import logging
from collections.abc import Collection, Mapping

import psycopg
from pydantic import BaseModel

from datalyst import telemetry
from datalyst.api.deps import AppServices
from datalyst.core.models import DataSourceInfo, User

logger = logging.getLogger(__name__)


def record(
    app: AppServices, by: User, action: str, target: str = "", details: str = ""
) -> None:
    """Call it when the change is made. It is made then, so a failure to write
    this down is only logged."""
    logger.info("%s: %s %s (%s)", by.email, action, target, details)
    try:
        app.metastore.audit.add(
            by.email, action, target, details, telemetry.request_id.get()
        )
    except psycopg.Error:
        logger.exception("Could not record who changed something")


def differences(before: BaseModel, after: BaseModel, names: Mapping[str, str]) -> str:
    """Such as "role: analyst → admin", for the fields in ``names``."""
    return "; ".join(
        f"{shown}: {_as_text(getattr(before, name))} → {_as_text(getattr(after, name))}"
        for name, shown in names.items()
        if getattr(before, name) != getattr(after, name)
    )


def added_and_removed(
    before: Collection[int], after: Collection[int], names: Mapping[int, str]
) -> str:
    """Such as "added a@x.io; removed b@x.io"."""
    changes = {"added": set(after) - set(before), "removed": set(before) - set(after)}
    return "; ".join(
        f"{verb} {named(ids, names)}" for verb, ids in changes.items() if ids
    )


def named(ids: Collection[int], names: Mapping[int, str]) -> str:
    return ", ".join(sorted(names.get(id_, f"number {id_}") for id_ in ids))


def emails(app: AppServices) -> dict[int, str]:
    return {user.id: user.email for user in app.metastore.users.all()}


def owner(app: AppServices, user_id: int) -> str:
    return f"of {named([user_id], emails(app))}"


def about_source(source: DataSourceInfo) -> str:
    who = "for everyone" if source.open_to_all else "only for some people"
    return f"{source.kind}, {who}"


def _as_text(value: object) -> str:
    if value is None or value in ("", []):
        return "none"
    if isinstance(value, bool):
        return "yes" if value else "no"
    return ", ".join(map(str, value)) if isinstance(value, list) else str(value)
