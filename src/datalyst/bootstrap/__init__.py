"""Puts the parts of Datalyst together, as the settings say."""

from datalyst.bootstrap.analyst import build_registry, build_retriever, build_service
from datalyst.bootstrap.metastore import open_metastore, open_ready_metastore
from datalyst.bootstrap.sign_in import build_auth, build_tokens
from datalyst.bootstrap.sources import (
    build_catalog,
    build_synchronizer,
    list_tables_now,
    open_datasource,
)
from datalyst.bootstrap.tracing import start_tracing
from datalyst.bootstrap.worker import build_worker

__all__ = [
    "build_auth",
    "build_catalog",
    "build_registry",
    "build_retriever",
    "build_service",
    "build_synchronizer",
    "build_tokens",
    "build_worker",
    "list_tables_now",
    "open_datasource",
    "open_metastore",
    "open_ready_metastore",
    "start_tracing",
]
