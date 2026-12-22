"""The database connection form, shared by "Add a data source" and editing one.

Built from ordinary widgets rather than ``st.form`` so that the fields follow
the choices (password or cloud sign-in, SSH tunnel on or off) as they change.

On an existing source the form never receives stored secrets (passwords, keys,
certificates): a field left empty keeps the stored value, and "Remove" clears
it. That is what the API's ``connection`` edit expects (see merge_secrets).
"""

from urllib.parse import quote

import streamlit as st

KINDS = {
    "postgresql": "PostgreSQL",
    "mysql": "MySQL or MariaDB",
    "sqlserver": "SQL Server or Azure SQL",
    "oracle": "Oracle",
    "clickhouse": "ClickHouse",
    "mongodb": "MongoDB",
    "sqlite": "SQLite file on the server",
}
PORTS = {
    "postgresql": 5432,
    "mysql": 3306,
    "sqlserver": 1433,
    "oracle": 1521,
    "clickhouse": 8123,
    "mongodb": 27017,
}
# Address schemes to the kind they belong to.
SCHEMES = {
    "postgres": "postgresql",
    "mssql": "sqlserver",
    "clickhousedb": "clickhouse",
}
SIGN_IN = {
    "password": "User name and password",
    "aws": "AWS IAM (RDS and Aurora)",
    "azure": "Microsoft Entra ID (Azure Database)",
    "gcp": "Google Cloud IAM (Cloud SQL)",
}
# SQL Server takes tokens only on Azure SQL; RDS and Cloud SQL use logins.
SQL_SERVER_SIGN_IN = {
    "password": "SQL Server login and password",
    "azure": "Microsoft Entra ID (Azure SQL)",
}
# Neither Oracle (on RDS) nor ClickHouse takes IAM tokens.
PASSWORD_ONLY = {"password": "User name and password"}
MONGODB_SIGN_IN = {
    "password": "User name and password, or a client certificate",
    "aws": "AWS IAM (Atlas)",
}
KIND_SIGN_IN = {
    "sqlserver": SQL_SERVER_SIGN_IN,
    "oracle": PASSWORD_ONLY,
    "clickhouse": PASSWORD_ONLY,
    "mongodb": MONGODB_SIGN_IN,
}
# Databases without "encrypt if the server can": what the default mode does, and
# what to set, as some encrypt on a port of their own.
TLS_PORTS = {
    "oracle": (
        "Default (not encrypted)",
        "Set the port to the encrypted (TCPS) one, usually 2484.",
    ),
    "clickhouse": (
        "Default (encrypted and checked on port 8443, otherwise not encrypted)",
        "Set the port to the encrypted (HTTPS) one, usually 8443.",
    ),
    "mongodb": (
        "Default (encrypted and checked for mongodb+srv, otherwise not encrypted)",
        "The port stays the same.",
    ),
}
EXTRA_OPTIONS = {
    "postgresql": "application_name=datalyst&options=-csearch_path%3Danalytics",
    "mysql": "charset=utf8mb4",
    "sqlserver": "instance=SQLEXPRESS (its port is then looked up)",
    "oracle": "sid=ORCL (instead of a service name)",
    "clickhouse": "secure=true",
    "mongodb": "authSource=admin (where the user is kept)&replicaSet=rs0",
}
TLS_MODES = {
    "": "Default (encrypt when the server offers it)",
    "disable": "Off: never encrypt",
    "prefer": "Prefer: encrypt when the server offers it",
    "require": "Require: always encrypt, don't check the certificate",
    "verify-ca": "Verify CA: encrypt and check the certificate is trusted",
    "verify-full": "Verify full: also check it is for this host name (safest)",
}
CERT_TYPES = ["pem", "crt", "cer", "key"]


def connection_form(key: str, current: dict | None = None) -> tuple[dict, list[str]]:
    """Draw the fields. Returns the connection to send and what is missing."""
    current = current or {}
    problems: list[str] = []
    editing = bool(current)
    by_url = st.radio(
        "Enter the connection as",
        ["fields", "url"],
        format_func={"fields": "Separate fields", "url": "Connection URL"}.get,
        horizontal=True,
        key=f"{key}-how",
    )
    if by_url == "url":
        connection = _url_fields(key, editing, problems)
        kind = _kind(connection.get("url"), current)
        if kind != "sqlite":
            connection.update(_sign_in(key, current, kind, with_password=False))
    else:
        connection = _fields(key, current, problems)
        kind = _kind(connection.get("url"), current)
    if kind == "sqlite":  # a file: nothing to encrypt, tunnel or sign in to
        return {k: v for k, v in connection.items() if k == "url"}, problems
    tls = _tls(key, current.get("tls") or {}, problems, kind)
    if tls is not None:
        connection["tls"] = tls
    ssh = _ssh(key, current.get("ssh"), problems)
    if ssh is not None:
        connection["ssh"] = ssh
    return connection, problems


def _kind(url: str | None, current: dict) -> str:
    scheme = (url or "").split("://", 1)[0].split("+")[0].lower() if url else ""
    scheme = scheme or current.get("kind") or ""
    return SCHEMES.get(scheme, scheme)


def _url_fields(key: str, editing: bool, problems: list[str]) -> dict:
    url = st.text_input(
        "Connection URL"
        + (" (leave empty to keep the current one)" if editing else ""),
        type="password",
        placeholder="postgresql://user:password@host:5432/database",
        key=f"{key}-url",
        help="A postgresql://, mysql://, sqlserver://, oracle://, "
        "clickhouse://, mongodb:// or mongodb+srv:// URL, including options such as ?sslmode=verify-full, ?ssl-mode=VERIFY_IDENTITY or "
        "?Encrypt=yes&TrustServerCertificate=no. For Oracle: "
        "oracle://user:password@host:1521/service_name.",
    ).strip()
    if not url and not editing:
        problems.append("Enter the connection URL.")
    return {"url": url} if url else {}  # empty: keep the saved address


def _fields(key: str, current: dict, problems: list[str]) -> dict:
    kinds = list(KINDS)
    kind = st.selectbox(
        "Database",
        kinds,
        index=kinds.index(current["kind"]) if current.get("kind") in kinds else 0,
        format_func=KINDS.get,
        key=f"{key}-kind",
    )
    if kind == "sqlite":
        return _sqlite_field(key, current, problems)
    srv = kind == "mongodb" and st.checkbox(
        "The address starts with mongodb+srv:// (Atlas)",
        value=bool(current.get("srv")),
        key=f"{key}-srv",
        help="The servers and ports are then looked up from this one name.",
    )
    host_col, port_col = st.columns([3, 1])
    host = host_col.text_input(
        "Host",
        value=current.get("host") or "",
        key=f"{key}-host",
        help="For a replica set, list the servers: db1:27017,db2:27017"
        if kind == "mongodb"
        else None,
    ).strip()
    port = port_col.number_input(
        "Port",
        min_value=1,
        max_value=65535,
        value=int(current.get("port") or PORTS[kind]),
        key=f"{key}-port-{kind}",
        disabled=srv,
    )
    database = st.text_input(
        "Service name" if kind == "oracle" else "Database name",
        value=current.get("database") or "",
        key=f"{key}-db",
    ).strip()
    user = st.text_input(
        "User", value=current.get("user") or "", key=f"{key}-user"
    ).strip()
    connection = _sign_in(key, current, kind, with_password=True)
    extra = st.text_input(
        "Extra URL options (optional)",
        value=current.get("query") or "",
        placeholder=EXTRA_OPTIONS[kind],
        key=f"{key}-query",
    ).strip()
    if not host:
        problems.append("Enter the host.")
    if not user and kind != "mongodb":  # a certificate or AWS names it there
        problems.append("Enter the user.")
    if kind == "mongodb" and not database:
        problems.append("Enter the database name.")
    if kind == "oracle" and not database and "sid=" not in extra.lower():
        problems.append("Enter the service name.")
    auth = quote(user, safe="") + "@" if user else ""
    several = kind == "mongodb" and "," in host  # each with its own port
    address = f"[{host}]" if ":" in host and not several else host
    # A named SQL Server instance's port is asked of the SQL Server Browser.
    named_instance = kind == "sqlserver" and "instance=" in extra.lower()
    no_port = named_instance or several or srv
    where = address if no_port else f"{address}:{int(port)}"
    url = f"{kind}{'+srv' if srv else ''}://{auth}{where}/{quote(database, safe='')}"
    connection["url"] = url + (f"?{extra.lstrip('?')}" if extra else "")
    return connection


def _sqlite_field(key: str, current: dict, problems: list[str]) -> dict:
    path = st.text_input(
        "File",
        value=(current.get("database") or "")
        if current.get("kind") == "sqlite"
        else "",
        placeholder="shop.db",
        key=f"{key}-file",
        help="The path inside the folder set by DATALYST_SQLITE_DIR on the server. "
        "Questions always see the file's latest data. To use a file from your own "
        "computer, upload it instead.",
    ).strip()
    if not path:
        problems.append("Enter the file's path.")
    return {"url": f"sqlite:///{quote(path.lstrip('/'))}"}


def _sign_in(key: str, current: dict, kind: str, *, with_password: bool) -> dict:
    cloud = current.get("cloud_auth") or {}
    labels = KIND_SIGN_IN.get(kind, SIGN_IN)
    methods = list(labels)
    provider = cloud.get("provider", "password")
    method = st.selectbox(
        "Sign in with",
        methods,
        index=methods.index(provider) if provider in methods else 0,
        format_func=labels.get,
        # Per kind: the choices differ, and a kept widget would show a stale one.
        key=f"{key}-signin-{kind if kind in KIND_SIGN_IN else 'other'}",
        help="Cloud sign-in uses this server's own cloud identity (instance role, "
        "managed identity or service account) to get a short-lived token, so no "
        "password is stored. The database user must be set up for it.",
    )
    connection: dict = {}
    if method == "password":
        stored = current.get("has_password")
        if not with_password:
            return connection
        password = st.text_input(
            "Password",
            type="password",
            key=f"{key}-password",
            placeholder="Saved: leave empty to keep it" if stored else "",
        )
        if password:
            connection["password"] = password
        elif stored and st.checkbox("Remove the saved password", key=f"{key}-nopw"):
            connection["password"] = ""
        return connection
    connection["password"] = ""  # the token is the password
    cloud_auth = {"provider": method}
    if method == "aws" and kind != "mongodb":
        region = st.text_input(
            "AWS region (optional)",
            value=cloud.get("region") or "",
            placeholder="worked out from an RDS host name, e.g. eu-west-1",
            key=f"{key}-region",
        ).strip()
        if region:
            cloud_auth["region"] = region
    connection["cloud_auth"] = cloud_auth
    return connection


def _tls(key: str, current: dict, problems: list[str], kind: str) -> dict | None:
    sql_server = kind == "sqlserver"
    labels = dict(TLS_MODES)
    if sql_server:
        # SQL Server always offers TLS, so the default and prefer encrypt.
        labels[""] = "Default (always encrypt, don't check the certificate)"
        labels["prefer"] = "Prefer: same as the default on SQL Server"
    if kind in TLS_PORTS:
        labels[""] = TLS_PORTS[kind][0]
        if current.get("mode") != "prefer":
            del labels["prefer"]
    with st.expander("Encryption (TLS)", expanded=bool(current), key=f"{key}-tls-open"):
        modes = list(labels)
        mode = st.selectbox(
            "Mode",
            modes,
            index=modes.index(current.get("mode") or ""),
            format_func=labels.get,
            key=f"{key}-tlsmode",
            help="Verify modes use your operating system's trusted CAs when no CA "
            "certificate is uploaded. Cloud databases need their provider's CA "
            "bundle (for example the Amazon RDS one).",
        )
        tls: dict = {"mode": mode or None}
        if kind in TLS_PORTS and mode not in ("", "disable"):
            st.caption(TLS_PORTS[kind][1])
        if mode == "disable":
            # No TLS, so saved certificates are of no use.
            for field in ("ca_cert", "client_cert", "client_key"):
                if current.get(f"has_{field}"):
                    tls[field] = ""
        else:
            _pem_upload(key, "CA certificate", "ca_cert", current, tls)
            if sql_server:
                # SQL Server has no certificate sign-in: drop any saved ones.
                for field in ("client_cert", "client_key"):
                    if current.get(f"has_{field}"):
                        tls[field] = ""
            else:
                st.caption("For servers that ask clients for a certificate:")
                _pem_upload(key, "Client certificate", "client_cert", current, tls)
                _pem_upload(key, "Client key", "client_key", current, tls)
    if not current and tls == {"mode": None}:
        return None
    return tls


def _pem_upload(key: str, label: str, field: str, current: dict, out: dict) -> None:
    saved = current.get(f"has_{field}")
    file = st.file_uploader(
        label + (" (saved: upload to replace)" if saved else ""),
        type=CERT_TYPES,
        key=f"{key}-{field}",
        max_upload_size=1,  # MB: certificates and keys are a few KB
    )
    if file is not None:
        out[field] = file.getvalue().decode("utf-8", "replace")
    elif saved and st.checkbox(
        f"Remove the saved {label.lower()}", key=f"{key}-rm-{field}"
    ):
        out[field] = ""


def _ssh(key: str, current: dict | None, problems: list[str]) -> dict | None:
    with st.expander("SSH tunnel", expanded=bool(current), key=f"{key}-ssh-open"):
        on = st.checkbox(
            "Connect through an SSH server (bastion or jump host)",
            value=bool(current),
            key=f"{key}-ssh",
        )
        if not on:
            return None
        current = current or {}
        host_col, port_col = st.columns([3, 1])
        host = host_col.text_input(
            "SSH host", value=current.get("host") or "", key=f"{key}-sshhost"
        ).strip()
        port = port_col.number_input(
            "SSH port",
            min_value=1,
            max_value=65535,
            value=int(current.get("port") or 22),
            key=f"{key}-sshport",
        )
        user = st.text_input(
            "SSH user", value=current.get("user") or "", key=f"{key}-sshuser"
        ).strip()
        ssh: dict = {"host": host, "port": int(port), "user": user}
        has_key, has_password = (
            current.get("has_private_key"),
            current.get("has_password"),
        )
        method = st.radio(
            "SSH sign-in",
            ["key", "password"],
            index=1 if has_password and not has_key else 0,
            format_func={"key": "Private key", "password": "Password"}.get,
            horizontal=True,
            key=f"{key}-sshauth",
        )
        if method == "key":
            file = st.file_uploader(
                "Private key" + (" (saved: upload to replace)" if has_key else ""),
                key=f"{key}-sshkey",
                max_upload_size=1,
                help="An OpenSSH or PEM private key (Ed25519, ECDSA or RSA).",
            )
            if file is not None:
                ssh["private_key"] = file.getvalue().decode("utf-8", "replace")
            elif not has_key:
                problems.append("Upload the SSH private key.")
            passphrase = st.text_input(
                "Key passphrase (if it has one)",
                type="password",
                key=f"{key}-sshpass",
                placeholder="Saved: leave empty to keep it"
                if current.get("has_passphrase")
                else "",
            )
            if passphrase:
                ssh["passphrase"] = passphrase
            ssh["password"] = ""
        else:
            password = st.text_input(
                "SSH password",
                type="password",
                key=f"{key}-sshpw",
                placeholder="Saved: leave empty to keep it" if has_password else "",
            )
            if password:
                ssh["password"] = password
            elif not has_password:
                problems.append("Enter the SSH password.")
            ssh["private_key"] = ""
            ssh["passphrase"] = ""
        saved_key = current.get("host_key_fingerprint")
        if saved_key:
            st.caption(f"Saved SSH server key: `{saved_key}`")
            if st.checkbox(
                "Forget it (the server was rebuilt): the next test saves the new one",
                key=f"{key}-forget",
            ):
                ssh["host_key"] = ""
        else:
            host_key = st.text_input(
                "SSH server key (optional)",
                key=f"{key}-hostkey",
                placeholder="ssh-ed25519 AAAA...",
                help="The server's public key, from its known_hosts line or "
                "/etc/ssh/ssh_host_*_key.pub. Left empty, the first test saves the "
                "key the server presents; after that a different key is refused.",
            ).strip()
            if host_key:
                ssh["host_key"] = host_key
        if not host:
            problems.append("Enter the SSH host.")
        if not user:
            problems.append("Enter the SSH user.")
    return ssh
