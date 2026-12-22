"""MongoDB 6.0 and later, including MongoDB Atlas.

The model writes queries as in the MongoDB shell. They are parsed here (never
run as JavaScript) and sent as an aggregation made only of stages that read,
on top of the read-only user an administrator should give Datalyst.
"""

import functools
import logging
import re
import threading
import time
import uuid
from collections.abc import Iterator, Sequence
from contextlib import closing
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

from bson import Binary, Code, Decimal128, Int64, ObjectId, Regex, Timestamp
from bson.codec_options import CodecOptions
from bson.raw_bson import RawBSONDocument
from pymongo import MongoClient
from pymongo.errors import (
    ConfigurationError as DriverConfigurationError,
)
from pymongo.errors import (
    ExecutionTimeout,
    OperationFailure,
    PyMongoError,
    ServerSelectionTimeoutError,
)

from datalyst.connectors.connection import (
    CloudProvider,
    ConnectionSettings,
    TlsMode,
    explain_tls_problem,
    host_list,
)
from datalyst.connectors.mongodb.fields import (
    joined_collections,
    query_fields,
    suggestions,
    unknown_fields,
    wrong_joins,
    wrong_values,
)
from datalyst.connectors.mongodb.introspection import (
    Collection,
    Shape,
    at_path,
    build_table,
    countable,
    distinct_pipeline,
    fingerprint,
    unique_fields,
)
from datalyst.connectors.mongodb.query import MongoQuery, parse_query
from datalyst.connectors.pem_files import PemFiles
from datalyst.connectors.tunnel import Tunnel
from datalyst.core.exceptions import (
    ConfigurationError,
    QueryExecutionError,
    query_failed,
)
from datalyst.core.interfaces import DataSource
from datalyst.core.models import (
    ColumnRef,
    ColumnStats,
    Containment,
    DataSchema,
    QueryResult,
    Table,
    TableFingerprint,
    TableKind,
    TableRef,
    ValueCount,
)
from datalyst.core.rows import take_rows

logger = logging.getLogger(__name__)

DEFAULT_PORT = 27017
TIMEOUT_MESSAGE = (
    "Query execution was interrupted: it ran longer than the maximum execution time."
)
SYSTEM_DATABASES = frozenset({"admin", "config", "local"})
ERRORS = (PyMongoError, OSError)
# Documents read from each end of a collection to learn its fields.
SHAPE_DOCUMENTS = 200
SHAPE_BYTES = 8_000_000
FIELDS_KEPT_SECONDS = 300
# How long to look for a field no read document has, before calling it missing.
FIELD_SEARCH_MS = 2000
# $sample picks at random only when it takes less than a twentieth.
SAMPLED_SHARE = 20
# Up to this size, fields that could be keys are counted to see if they are
# unique. Bigger collections rely on their unique indexes.
STATS_MAX_DOCUMENTS = 1_000_000
RAW = CodecOptions(document_class=RawBSONDocument)

GUIDE = """\
- Write it as one MongoDB shell query: db.orders.aggregate([ ... ]). Only plain \
values are read: no variables, no functions, no JavaScript.
- The tables are collections and the columns are their fields. A name with dots is a \
field inside an object (address.city). "in items[]" after a type means the field is \
inside the list items: $unwind "$items" before grouping or summing by it.
- A misspelled field gives no error, only empty answers: use names exactly as listed.
- Compare "date" fields with ISODate("2025-01-31") and "objectId" fields with \
ObjectId("..."), never with a text.
- $lookup gives a list: $unwind it, with preserveNullAndEmptyArrays: true when rows \
without a match must stay.
- End with $project: give each result column a clear name, and leave out _id \
({ _id: 0 }) unless it is asked for."""


class MongoDataSource(DataSource):
    query_language = "MongoDB"
    code_language = "javascript"
    sql_dialect = "mongodb"
    text_date_function = "$dateFromString"
    row_limit_syntax = "{ $limit: n }"
    table_rule = "Name collections without their database, e.g. db.orders."
    query_guide = GUIDE

    def __init__(
        self,
        url: str | ConnectionSettings,
        *,
        timeout_seconds: float = 30,
        max_rows: int = 1000,
        include_schemas: list[str] | None = None,
        pool_max_size: int = 5,
        connect_timeout_seconds: float = 10,
        learn_ssh_host_key: bool = False,
    ) -> None:
        connection = (
            url if isinstance(url, ConnectionSettings) else ConnectionSettings(url=url)
        )
        parts = urlsplit(connection.url)
        self.default_schema = unquote(parts.path.lstrip("/"))
        if not self.default_schema:
            raise ConfigurationError(
                "Give the database, as in mongodb://user:password@host:27017/shop. "
                "If the user is kept in another database, add ?authSource=admin."
            )
        self._databases = list(include_schemas or []) or [self.default_schema]
        if system := SYSTEM_DATABASES & {self.default_schema, *self._databases}:
            raise ConfigurationError(
                f"'{min(system)}' is MongoDB's own database: give the one with your data."
            )
        self._connection = connection
        self._hosts = host_list(connection.url)
        self._options = _tls_options(connection)
        self._pem = PemFiles()
        self._tunnel = self._make_tunnel(connect_timeout_seconds, learn_ssh_host_key)
        self._timeout_ms = int(timeout_seconds * 1000)
        self._max_rows = max_rows
        self._pool_size = pool_max_size
        self._connect_ms = int(connect_timeout_seconds * 1000)
        self._lock = threading.Lock()
        self._client: MongoClient | None = None
        self._version: str | None = None
        self._fields: dict[tuple[str, str], tuple[float, dict[str, str]]] = {}

    @property
    def dialect(self) -> str:
        """What the AI model is told it writes for, version included."""
        if self._version is None:
            try:
                self._version = self._connected().server_info()["version"]
            except (*ERRORS, QueryExecutionError):
                return "MongoDB"
        return f"MongoDB {'.'.join(self._version.split('.')[:2])}"

    def validate(self, query: str) -> str:
        parse_query(query)
        return query.strip().rstrip(";").strip()

    def check(self) -> None:
        if self._tunnel is not None:
            self._tunnel.check_remote()
        try:
            self._connected().admin.command("ping")
            found = self._collections()
        except ERRORS as e:
            raise QueryExecutionError(self._message(e)) from e
        if not found:
            raise QueryExecutionError(
                f"The database '{', '.join(self._databases)}' has no collections this "
                "user can see. MongoDB doesn't say when a database doesn't exist: "
                "check its name (capital letters count) and the user's rights."
            )

    @property
    def learned_ssh_host_key(self) -> str | None:
        return self._tunnel.learned_host_key if self._tunnel else None

    def execute(self, query: str) -> QueryResult:
        parsed = parse_query(query)
        database = parsed.database or self.default_schema
        if database not in {self.default_schema, *self._databases}:
            raise QueryExecutionError(f"The database '{database}' is not connected.")
        start = time.perf_counter()
        try:
            self._check_fields(database, parsed)
            found = self._aggregate(
                database,
                parsed.collection,
                [*parsed.pipeline, {"$limit": self._max_rows + 1}],
            )
            with closing(found):
                documents, truncated = _take_documents(found, self._max_rows)
        except ERRORS as e:
            raise query_failed(self._message(e)) from e
        if not documents and parsed.count_name:
            documents = [{parsed.count_name: 0}]
        columns, rows = _table(documents)
        return QueryResult(
            columns=columns,
            rows=rows,
            row_count=len(rows),
            truncated=truncated,
            elapsed_ms=round((time.perf_counter() - start) * 1000, 2),
        )

    # Structure ----------------------------------------------------------------

    def get_schema(self) -> DataSchema:
        return DataSchema(tables=self.describe_tables())

    def fingerprints(self) -> list[TableFingerprint]:
        return [
            fingerprint(collection, *self._look_into(collection))
            for collection in self._found()
        ]

    def describe_tables(self, tables: Sequence[TableRef] | None = None) -> list[Table]:
        wanted = None if tables is None else set(tables)
        return [
            build_table(collection, *self._look_into(collection))
            for collection in self._found()
            if wanted is None or collection.ref in wanted
        ]

    def column_stats(self, table: TableRef) -> list[ColumnStats]:
        """MongoDB keeps no statistics, and the sampled documents can't show
        whether a field of a big collection is unique, which is what makes links
        to it findable. A unique index says so; otherwise, fields that could be
        keys are counted, in collections that aren't too big."""
        # The profiler decides what a type is; imported here as it is the only
        # thing a connector needs from there.
        from datalyst.enrichment.profiler import type_family

        found = self.describe_tables([table])
        if not found or found[0].kind == TableKind.VIEW or not found[0].row_estimate:
            return []  # views aren't counted: each count runs the view
        count = found[0].row_estimate
        names = {column.name for column in found[0].columns}
        indexed = self._unique_indexed(table) & names
        stats = [ColumnStats(column=name, distinct=float(count)) for name in indexed]
        if count > STATS_MAX_DOCUMENTS:
            return stats
        keys = ("integer", "text", "uuid")
        for path in countable(found[0], lambda kind: type_family(kind) in keys):
            if path in indexed:
                continue
            try:
                [row] = list(
                    self._aggregate(
                        table.schema_name, table.name, distinct_pipeline(path)
                    )
                ) or [None]
            except ERRORS as e:  # too slow: the sampled documents have to do
                logger.info(
                    "No counts for %s: %s", table.qualified_name, self._message(e)
                )
                break
            if row and row["total"]:
                stats.append(
                    ColumnStats(
                        column=path,
                        distinct=float(row["values"]),
                        null_fraction=round(row["nulls"] / row["total"], 4),
                    )
                )
        return stats

    def sample_rows(self, table: TableRef, limit: int = 100) -> QueryResult:
        found = self.describe_tables([table])
        if not found:
            raise QueryExecutionError(f"Table {table.qualified_name} does not exist.")
        start = time.perf_counter()
        paths = [column.name for column in found[0].columns]
        documents = self._read(
            table, [{"$sample": {"size": limit}}], f"sample {table.qualified_name}"
        )
        rows = [[_plain(at_path(one, path)) for path in paths] for one in documents]
        return QueryResult(
            columns=paths,
            rows=rows,
            row_count=len(rows),
            elapsed_ms=round((time.perf_counter() - start) * 1000, 2),
        )

    def top_values(
        self, column: ColumnRef, limit: int = 50, scan_rows: int = 10_000
    ) -> list[ValueCount]:
        action = f"read values of {column.qualified_name}"
        documents = self._read(
            column.table,
            [
                *self._some(column.table, scan_rows),
                *_values(column.column),
                {"$group": {"_id": "$v", "n": {"$sum": 1}}},
                {"$sort": {"n": -1, "_id": 1}},
                {"$limit": limit},
            ],
            action,
        )
        return [
            ValueCount(value=_text(one["_id"]), count=one["n"]) for one in documents
        ]

    def containment(
        self, child: ColumnRef, parent: ColumnRef, sample_size: int = 1000
    ) -> Containment:
        action = f"compare {child.qualified_name} with {parent.qualified_name}"
        found = self._read(
            child.table,
            [
                *self._some(child.table, sample_size * 20),
                *_values(child.column),
                {"$group": {"_id": "$v"}},
                {"$limit": sample_size},
            ],
            action,
        )
        # 0 and '' are often written where there is no value.
        values = [one["_id"] for one in found if one["_id"] not in (0, "")]
        if not values:
            return Containment(sampled=0, matched=0)
        matched = self._read(
            parent.table,
            [
                {"$match": {parent.column: {"$in": values}}},
                *_values(parent.column),
                {"$match": {"v": {"$in": values}}},
                {"$group": {"_id": "$v"}},
                {"$count": "n"},
            ],
            action,
        )
        return Containment(
            sampled=len(values), matched=matched[0]["n"] if matched else 0
        )

    def close(self) -> None:
        with self._lock:
            client, self._client = self._client, None
        if client is not None:
            client.close()
        if self._tunnel is not None:
            self._tunnel.close()
        self._pem.close()

    # Connecting ---------------------------------------------------------------

    def _make_tunnel(self, timeout: float, learn: bool) -> Tunnel | None:
        if not self._connection.ssh:
            return None
        srv = urlsplit(self._connection.url).scheme.lower().endswith("+srv")
        if srv or len(self._hosts) != 1:
            raise ConfigurationError(
                "An SSH tunnel leads to one server: give a mongodb:// address with a "
                "single host and port, not mongodb+srv:// or a list of hosts."
            )
        host, port = self._hosts[0]
        return Tunnel(
            self._connection.ssh,
            host,
            port or DEFAULT_PORT,
            timeout_seconds=timeout,
            learn_host_key=learn,
        )

    def _connected(self) -> MongoClient:
        with self._lock:
            if self._client is None:
                self._client = self._connect()
            return self._client

    def _connect(self) -> MongoClient:
        url, options = self._connection.url, dict(self._options)
        tls = self._connection.tls
        if tls and tls.ca_cert:
            options["tlsCAFile"] = self._pem.write("ca.pem", tls.ca_cert)
        if tls and tls.client_cert and tls.client_key:
            options["tlsCertificateKeyFile"] = self._pem.write(
                "client.pem", tls.client_key + tls.client_cert
            )
        if self._tunnel is not None:
            url = _with_host(url, f"127.0.0.1:{self._tunnel.start()}")
            # Otherwise the driver goes on to the addresses the servers know each
            # other by, around the tunnel.
            url = _without_option(url, "replicaset")
            options["directConnection"] = True
        try:
            client: MongoClient = MongoClient(
                url,
                appname="Datalyst",
                maxPoolSize=self._pool_size,
                connect=False,
                serverSelectionTimeoutMS=self._connect_ms,
                connectTimeoutMS=self._connect_ms,
                # The server stops first; this is for one that stopped answering.
                socketTimeoutMS=self._timeout_ms + 5000,
                waitQueueTimeoutMS=self._connect_ms,
                uuidRepresentation="standard",
                # A text that isn't valid UTF-8 shouldn't make a row unreadable.
                unicode_decode_error_handler="replace",
                **options,
            )
        except (DriverConfigurationError, ValueError, OSError) as e:
            raise QueryExecutionError(self._message(e)) from e
        if self._tunnel is not None:
            _check_name(client, self._hosts[0][0])
        return client

    # Reading ------------------------------------------------------------------

    def _aggregate(
        self, database: str, collection: str, pipeline: list, *, raw: bool = False
    ) -> Iterator[Any]:
        source = self._connected()[database][collection]
        if raw:
            source = source.with_options(codec_options=RAW)
        with source.aggregate(pipeline, maxTimeMS=self._timeout_ms) as cursor:
            yield from cursor

    def _read(self, table: TableRef, pipeline: list, action: str) -> list[dict]:
        try:
            return list(self._aggregate(table.schema_name, table.name, pipeline))
        except ERRORS as e:
            raise QueryExecutionError(f"Could not {action}: {self._message(e)}") from e

    def _some(self, table: TableRef, size: int) -> list[dict]:
        """Stages that keep some documents from all over a big collection."""
        try:
            count = self._count(table.schema_name, table.name)
        except ERRORS:
            count = 0  # a view: not counted
        if count > size * SAMPLED_SHARE:
            return [{"$sample": {"size": size}}]
        return [{"$limit": size * SAMPLED_SHARE}]

    def _unique_indexed(self, table: TableRef) -> set[str]:
        try:
            source = self._connected()[table.schema_name][table.name]
            return unique_fields(source.list_indexes())
        except ERRORS:
            return set()  # a view, or not allowed to list them

    def _count(self, database: str, collection: str) -> int:
        return self._connected()[database][collection].estimated_document_count(
            maxTimeMS=self._timeout_ms
        )

    def _found(self) -> list[Collection]:
        try:
            return self._collections()
        except ERRORS as e:
            raise QueryExecutionError(
                f"Could not read schema: {self._message(e)}"
            ) from e

    def _collections(self) -> list[Collection]:
        found = []
        for database in self._databases:
            source = self._connected()[database]
            try:
                listed = list(source.list_collections())
            except OperationFailure as e:
                if e.code != 13:
                    raise
                # A user with rights on some collections may only see their names.
                listed = list(
                    source.list_collections(nameOnly=True, authorizedCollections=True)
                )
            for one in listed:
                rules = one.get("options", {}).get("validator", {})
                rules = rules.get("$jsonSchema") if isinstance(rules, dict) else None
                if not one["name"].startswith("system."):
                    found.append(
                        Collection(
                            database=database,
                            name=one["name"],
                            kind=one.get("type", "collection"),
                            rules=rules if isinstance(rules, dict) else {},
                        )
                    )
        return sorted(found, key=lambda c: (c.database, c.name))

    def _look_into(self, collection: Collection) -> tuple[Shape, int | None]:
        plain = collection.kind == "collection"
        orders: list[list[dict]] = [[{"$sort": {"_id": 1}}], [{"$sort": {"_id": -1}}]]
        try:
            count = (
                None
                if collection.kind == "view"
                else self._count(collection.database, collection.name)
            )
            if not plain or (count or 0) <= SHAPE_DOCUMENTS:
                orders = orders[:1] if plain else [[]]  # not sorted by _id: slow
            documents: list[dict] = []
            for order in orders:
                size = 0
                for one in self._aggregate(
                    collection.database,
                    collection.name,
                    [*order, {"$limit": SHAPE_DOCUMENTS}],
                    raw=True,
                ):
                    documents.append(_unpack(one))
                    size += len(one.raw)
                    if size > SHAPE_BYTES:
                        break
        except ERRORS as e:
            if isinstance(e, OperationFailure) and e.code == 13:
                return Shape(), None  # listed, but this user may not read it
            raise QueryExecutionError(
                f"Could not read {collection.ref.qualified_name}: {self._message(e)}"
            ) from e
        return Shape.of(documents), count

    # Checking a query's fields --------------------------------------------------

    def _check_fields(self, database: str, query: MongoQuery) -> None:
        collections = {
            name: self._fields_of(database, name) for name in query.collections
        }
        if not all(collections.values()):
            return  # empty, or not readable: nothing to compare with
        merged = query_fields(query, collections)
        for path in unknown_fields(query, merged):
            if not self._used_anywhere(database, query, path):
                raise QueryExecutionError(
                    f'column "{path}" does not exist in '
                    f"{', '.join(query.collections)}.{suggestions(path, merged)}"
                )
        problems = [*wrong_values(query, merged), *wrong_joins(query, collections)]
        if problems:
            raise QueryExecutionError(" ".join(problems))

    def _used_anywhere(self, database: str, query: MongoQuery, path: str) -> bool:
        first, _, rest = path.partition(".")
        joined = joined_collections(query).get(first)
        if joined and rest:
            return self._has(database, joined, rest)
        return any(self._has(database, name, path) for name in query.collections)

    def _fields_of(self, database: str, name: str) -> dict[str, str]:
        kept = self._fields.get((database, name))
        if kept and time.monotonic() - kept[0] < FIELDS_KEPT_SECONDS:
            return kept[1]
        collection = next(
            (
                c
                for c in self._collections()
                if (c.database, c.name) == (database, name)
            ),
            None,
        )
        if collection is None:
            raise QueryExecutionError(
                f'relation "{name}" does not exist in the database {database}.'
            )
        table = build_table(collection, *self._look_into(collection))
        fields = {column.name: column.data_type for column in table.columns}
        self._fields[(database, name)] = (time.monotonic(), fields)
        return fields

    def _has(self, database: str, name: str, path: str) -> bool:
        """Whether any document has the field: a rare one may be missing from
        those read. A search that finds nothing in time counts as a no."""
        try:
            found = self._connected()[database][name].find_one(
                {path: {"$exists": True}}, {"_id": 1}, max_time_ms=FIELD_SEARCH_MS
            )
        except ExecutionTimeout:
            return False
        return found is not None

    def _message(self, error: BaseException) -> str:
        text = " ".join(str(error).split())
        code = error.code if isinstance(error, OperationFailure) else None
        if isinstance(error, ExecutionTimeout) or code in (50, 262):
            return TIMEOUT_MESSAGE
        if code in (18, 8000):
            return (
                "Login failed: the user name or password is wrong, or the user is "
                "kept in another database (add ?authSource=admin)."
            )
        if code == 13:
            reason = re.split(r" to execute command|, full error", text)[0]
            return (
                f"This user may not read that ({reason}). Check the database's name "
                "and the user's rights."
            )
        if isinstance(error, OperationFailure):
            return text.split(", full error")[0]
        if explained := explain_tls_problem(text):
            return explained
        where = ", ".join(f"{h}:{p or DEFAULT_PORT}" for h, p in self._hosts)
        if "nodename nor servname" in text or "Name or service not known" in text:
            return f"Could not find the server '{self._hosts[0][0]}'."
        if "No address associated" in text or "name resolution" in text:
            return f"Could not find the server '{self._hosts[0][0]}'."
        if "DNS" in text or "SRV" in text:
            return f"Could not look up the address {self._hosts[0][0]}: {text}"
        if isinstance(error, ServerSelectionTimeoutError):
            reason = re.split(r" \(configured timeouts|, Timeout:", text)[0]
            return (
                f"Could not connect to {where}: {reason}. Check the host and port, "
                "whether this server needs TLS, and whether it lets this machine in "
                "(Atlas has an IP access list)."
            )
        if "timed out" in text:
            return TIMEOUT_MESSAGE
        return text or type(error).__name__


def _tls_options(connection: ConnectionSettings) -> dict[str, Any]:
    """The driver's options for the chosen encryption and sign-in."""
    options: dict[str, Any] = {}
    tls, parts = connection.tls, urlsplit(connection.url)
    mode = tls.mode if tls else None
    if mode is None and tls and (tls.ca_cert or tls.client_cert):
        mode = TlsMode.VERIFY_FULL
    if mode == TlsMode.PREFER:
        raise ConfigurationError(
            "MongoDB can't choose whether to encrypt: choose disable, require or a "
            "verify mode."
        )
    if connection.cloud_auth:
        if connection.cloud_auth.provider != CloudProvider.AWS:
            raise ConfigurationError(
                "For MongoDB only AWS IAM sign-in can be chosen here. For Microsoft "
                "Entra ID or Google Cloud, add to the address: "
                "authMechanism=MONGODB-OIDC&authMechanismProperties="
                "ENVIRONMENT:azure,TOKEN_RESOURCE:<audience>"
            )
        if parts.password:
            raise ConfigurationError("AWS IAM sign-in takes no password: leave it out.")
        options |= {"authMechanism": "MONGODB-AWS", "authSource": "$external"}
        mode = mode or TlsMode.VERIFY_FULL
    elif tls and tls.client_cert and not parts.password:
        options |= {"authMechanism": "MONGODB-X509", "authSource": "$external"}
    if mode is not None:
        options["tls"] = mode != TlsMode.DISABLE
        if mode == TlsMode.REQUIRE:
            options["tlsAllowInvalidCertificates"] = True
        elif mode == TlsMode.VERIFY_CA:
            options["tlsAllowInvalidHostnames"] = True
    return options


def _check_name(client: MongoClient, host: str) -> None:
    """Check the certificate against the server's real name, not the tunnel's
    local address. The driver has no option for it."""
    context = client.options.pool_options._ssl_context
    if context is None:
        return
    wrap = context.wrap_socket

    @functools.wraps(wrap)
    def named(sock: Any, *args: Any, **options: Any) -> Any:
        return wrap(sock, *args, **{**options, "server_hostname": host})

    try:
        context.wrap_socket = named
    except AttributeError as e:
        raise ConfigurationError(
            "TLS through an SSH tunnel doesn't work with the pyopenssl package "
            "installed: remove it."
        ) from e


def _with_host(url: str, host: str) -> str:
    parts = urlsplit(url)
    user, at, _ = parts.netloc.rpartition("@")
    return urlunsplit(parts._replace(netloc=f"{user}{at}{host}"))


def _without_option(url: str, name: str) -> str:
    parts = urlsplit(url)
    kept = [(k, v) for k, v in parse_qsl(parts.query) if k.lower() != name]
    return urlunsplit(parts._replace(query=urlencode(kept)))


def _values(path: str) -> list[dict]:
    """Stages giving each value at a path as ``v``, those inside lists too.
    Unwinding something that isn't a list leaves it as it is."""
    parts = path.split(".")
    steps = [".".join(parts[: i + 1]) for i in range(len(parts))]
    return [
        {"$project": {"_id": 1 if parts[0] == "_id" else 0, path: 1}},
        *({"$unwind": f"${step}"} for step in steps),
        {"$project": {"_id": 0, "v": f"${path}"}},
        {"$match": {"v": {"$ne": None}}},
    ]


def _take_documents(found: Iterator[dict], limit: int) -> tuple[list[dict], bool]:
    """``take_rows`` for documents, whose fields differ."""
    names: list[list[str]] = []

    def values() -> Iterator[list]:
        for document in found:
            names.append(list(document))
            yield list(document.values())

    rows, truncated = take_rows(values(), limit)
    kept = zip(names, rows, strict=False)
    return [dict(zip(n, row, strict=True)) for n, row in kept], truncated


def _table(documents: list[dict]) -> tuple[list[str], list[list]]:
    """Documents as rows. A grouping by several fields gives them as one _id
    object; each becomes a column of its own."""
    flat = []
    for document in documents:
        key = document.get("_id")
        if isinstance(key, dict) and not key.keys() & (document.keys() - {"_id"}):
            document = {**key, **{k: v for k, v in document.items() if k != "_id"}}
        flat.append(document)
    columns = list(dict.fromkeys(name for one in flat for name in one))
    return columns, [[_plain(one.get(name)) for name in columns] for one in flat]


def _unpack(value: Any) -> Any:
    if isinstance(value, RawBSONDocument):
        return {k: _unpack(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_unpack(v) for v in value]
    return value


def _plain(value: Any) -> Any:
    if value is None or isinstance(value, bool | str | float | datetime):
        return value
    if isinstance(value, Int64):
        return int(value)
    if isinstance(value, Decimal128):
        return value.to_decimal()
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, Timestamp):
        return value.as_datetime().astimezone(UTC).replace(tzinfo=None)
    if isinstance(value, Regex):
        return f"/{value.pattern}/"
    if isinstance(value, Binary) and value.subtype in (3, 4):
        return str(uuid.UUID(bytes=bytes(value)))
    if isinstance(value, bytes):
        return bytes(value)
    if isinstance(value, int):
        return value
    return str(value) if isinstance(value, ObjectId | uuid.UUID | Code) else repr(value)


def _text(value: Any) -> str:
    plain = _plain(value)
    if isinstance(plain, bool):
        return str(plain).lower()
    return plain.isoformat() if isinstance(plain, datetime) else str(plain)
