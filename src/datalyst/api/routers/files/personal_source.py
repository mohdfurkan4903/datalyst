from dataclasses import dataclass

from datalyst.api.deps import AppServices
from datalyst.api.routers.files.stores import files_root
from datalyst.connectors.files import FileStore
from datalyst.core.exceptions import ConfigurationError, NotFoundError
from datalyst.core.models import DataSourceInfo
from datalyst.core.names import personal_name
from datalyst.security import Principal


@dataclass(frozen=True)
class PersonalSource:
    """The source for the files a user attaches in chats, and its folder."""

    source: DataSourceInfo
    store: FileStore
    is_new: bool


def open_personal_source(app: AppServices, user: Principal) -> PersonalSource:
    """Makes it on first use."""
    name = personal_name(user.user.id)
    try:
        source = app.metastore.sources.get_by_name(name)
    except NotFoundError:
        created = _create(app, user, name)
        if created is not None:
            return created
        source = app.metastore.sources.get_by_name(name)
    if source.owner_id != user.user.id or source.kind != FileStore.scheme:
        raise ConfigurationError("Your uploads could not be set up. Ask an admin.")
    url = app.metastore.sources.connection_url(source.id)
    store = FileStore.from_url(files_root(app), url)
    return PersonalSource(source, store, is_new=False)


def _create(app: AppServices, user: Principal, name: str) -> PersonalSource | None:
    """Returns None if files attached at the same moment, from another tab, made
    it first."""
    store = FileStore.create(files_root(app))
    try:
        source = app.metastore.sources.create(
            name,
            store.scheme,
            store.url,
            owner_id=user.user.id,
            open_to_all=False,
        )
    except ConfigurationError:
        store.destroy()
        return None
    except BaseException:
        store.destroy()
        raise
    return PersonalSource(source, store, is_new=True)
