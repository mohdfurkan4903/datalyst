from dataclasses import dataclass
from urllib.parse import quote

import streamlit as st

from ui.views.connection_form.databases import (
    DATABASES,
    KIND_LABELS,
    SQLITE,
    Database,
    database_of,
)
from ui.views.connection_form.secret_fields import secret_field
from ui.views.connection_form.sign_in import sign_in_fields


@dataclass(frozen=True)
class Address:
    kind: str
    host: str
    port: int
    database: str
    user: str
    options: str  # as they follow the "?" in an address
    is_srv: bool  # the servers and their ports are looked up from the host

    @property
    def url(self) -> str:
        scheme = f"{self.kind}+srv" if self.is_srv else self.kind
        user = f"{quote(self.user, safe='')}@" if self.user else ""
        database = quote(self.database, safe="")
        options = f"?{self.options.lstrip('?')}" if self.options else ""
        return f"{scheme}://{user}{self._server}/{database}{options}"

    @property
    def problems(self) -> list[str]:
        needs = database_of(self.kind)
        problems = []
        if not self.host:
            problems.append("Enter the host.")
        if needs.user_is_required and not self.user:
            problems.append("Enter the user.")
        has_database = self.database or self._has_option(needs.option_for_database)
        if needs.missing_database and not has_database:
            problems.append(needs.missing_database)
        return problems

    @property
    def _server(self) -> str:
        needs = database_of(self.kind)
        if needs.can_have_several_hosts and "," in self.host:
            return self.host  # each with its own port
        host = f"[{self.host}]" if ":" in self.host else self.host
        if self.is_srv or self._has_option(needs.option_for_port):
            return host
        return f"{host}:{self.port}"

    def _has_option(self, option: str | None) -> bool:
        return option is not None and option in self.options.lower()


def url_field(key: str, *, is_saved: bool) -> tuple[dict, list[str]]:
    """The connection and what is missing."""
    hint = " (leave empty to keep the current one)" if is_saved else ""
    url = secret_field(
        f"Connection URL{hint}",
        f"{key}-url",
        placeholder="postgresql://user:password@host:5432/database",
        help="A postgresql://, mysql://, sqlserver://, oracle://, "
        "clickhouse://, mongodb:// or mongodb+srv:// URL, including options such as "
        "?sslmode=verify-full, ?ssl-mode=VERIFY_IDENTITY or "
        "?Encrypt=yes&TrustServerCertificate=no. For Oracle: "
        "oracle://user:password@host:1521/service_name.",
    ).strip()
    if url:
        return {"url": url}, []
    return {}, [] if is_saved else ["Enter the connection URL."]


def address_fields(key: str, current: dict) -> tuple[dict, list[str]]:
    """The connection, with how to sign in, and what is missing."""
    kinds = list(KIND_LABELS)
    saved_kind = current.get("kind")
    kind = st.selectbox(
        "Database",
        kinds,
        index=kinds.index(saved_kind) if saved_kind in kinds else 0,
        format_func=KIND_LABELS.get,
        key=f"{key}-kind",
    )
    if kind == SQLITE:
        saved_path = current.get("database") if saved_kind == SQLITE else None
        return _sqlite_field(key, saved_path or "")

    needs = DATABASES[kind]
    is_srv = needs.can_have_several_hosts and _srv_checkbox(key, current)
    host, port = _host_and_port(key, current, kind, port_is_looked_up=is_srv)
    database = _text_field(needs.database_label, f"{key}-db", current.get("database"))
    user = _text_field("User", f"{key}-user", current.get("user"))
    sign_in = sign_in_fields(key, current, kind, asks_password=True)
    options = _options_field(key, current, needs)
    address = Address(kind, host, port, database, user, options, is_srv)
    return sign_in | {"url": address.url}, address.problems


def _srv_checkbox(key: str, current: dict) -> bool:
    return st.checkbox(
        "The address starts with mongodb+srv:// (Atlas)",
        value=bool(current.get("srv")),
        key=f"{key}-srv",
        help="The servers and ports are then looked up from this one name.",
    )


def _host_and_port(
    key: str, current: dict, kind: str, *, port_is_looked_up: bool
) -> tuple[str, int]:
    needs = DATABASES[kind]
    host_column, port_column = st.columns([3, 1])
    host = host_column.text_input(
        "Host",
        value=current.get("host") or "",
        key=f"{key}-host",
        help="For a replica set, list the servers: db1:27017,db2:27017"
        if needs.can_have_several_hosts
        else None,
    ).strip()
    port = port_column.number_input(
        "Port",
        min_value=1,
        max_value=65535,
        value=int(current.get("port") or needs.port),
        key=f"{key}-port-{kind}",
        disabled=port_is_looked_up,
    )
    return host, int(port)


def _options_field(key: str, current: dict, needs: Database) -> str:
    return st.text_input(
        "Extra URL options (optional)",
        value=current.get("query") or "",
        placeholder=needs.options_example,
        key=f"{key}-query",
    ).strip()


def _text_field(label: str, key: str, saved: str | None) -> str:
    return st.text_input(label, value=saved or "", key=key).strip()


def _sqlite_field(key: str, saved_path: str) -> tuple[dict, list[str]]:
    path = st.text_input(
        "File",
        value=saved_path,
        placeholder="shop.db",
        key=f"{key}-file",
        help="The path inside the folder set by DATALYST_SQLITE_DIR on the server. "
        "Questions always see the file's latest data. To use a file from your own "
        "computer, upload it instead.",
    ).strip()
    problems = [] if path else ["Enter the file's path."]
    return {"url": f"sqlite:///{quote(path.lstrip('/'))}"}, problems
