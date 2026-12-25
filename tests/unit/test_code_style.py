"""The rules in CONTRIBUTING.md, for the folders that already follow them."""

import ast
from pathlib import Path

import pytest

REPOSITORY = Path(__file__).parents[2]
SOURCE = REPOSITORY / "src"
CLEAN_FOLDERS = [
    "datalyst/agent",
    "datalyst/api/routers/files",
    "datalyst/api/routers/oauth",
    "datalyst/api/routers/sources",
    "datalyst/bootstrap",
    "datalyst/catalog",
    "datalyst/cli",
    "datalyst/config",
    "datalyst/connectors/clickhouse",
    "datalyst/connectors/files",
    "datalyst/connectors/mongodb",
    "datalyst/connectors/mongodb/fields",
    "datalyst/connectors/mongodb/shell",
    "datalyst/connectors/mysql",
    "datalyst/connectors/oracle",
    "datalyst/connectors/postgres",
    "datalyst/connectors/s3",
    "datalyst/connectors/sheets",
    "datalyst/connectors/sqlite",
    "datalyst/connectors/sqlserver",
    "datalyst/connectors/tunnel",
    "datalyst/core/connection",
    "datalyst/core/models",
    "datalyst/enrichment",
    "datalyst/llm/speech",
    "datalyst/mcp_server",
    "datalyst/metastore/repositories/catalog",
    "datalyst/metastore/repositories/oauth",
    "datalyst/metastore/repositories/sources",
    "datalyst/metastore/repositories/traces",
    "datalyst/pdf",
    "datalyst/services/auth",
    "datalyst/services/configuration",
    "datalyst/services/oauth",
    "datalyst/services/questions",
    "datalyst/services/routing",
    "datalyst/sync",
    "datalyst/telemetry",
    "ui/charts",
    "ui/client",
    "ui/result_data",
    "ui/results",
    "ui/session",
    "ui/sidebar",
    "ui/speech",
    "ui/traces",
    "ui/views/ask",
    "ui/views/catalog",
    "ui/views/connect",
    "ui/views/connection_form",
    "ui/views/pdf",
    "ui/views/s3",
    "ui/views/settings",
    "ui/views/sheets",
    "ui/views/sources",
    "ui/views/traces",
    "ui/views/users",
]
MOST_LINES_IN_FILE = 200
MOST_LINES_IN_FUNCTION = 50

FILES = [
    path
    for folder in CLEAN_FOLDERS
    for parent in (SOURCE, REPOSITORY)
    for path in (parent / folder).rglob("*.py")
]


def _module_name(path: Path) -> str:
    parent = SOURCE if path.is_relative_to(SOURCE) else REPOSITORY
    parts = path.relative_to(parent).with_suffix("").parts
    return ".".join(parts).removesuffix(".__init__")


def _imports(path: Path) -> list[ast.ImportFrom]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [node for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]


@pytest.mark.parametrize("path", FILES, ids=_module_name)
def test_files_and_functions_are_short(path):
    text = path.read_text(encoding="utf-8")
    assert len(text.splitlines()) <= MOST_LINES_IN_FILE
    too_long = [
        node.name
        for node in ast.walk(ast.parse(text))
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        and node.end_lineno - node.lineno >= MOST_LINES_IN_FUNCTION
    ]
    assert too_long == []


@pytest.mark.parametrize("path", FILES, ids=_module_name)
def test_private_names_stay_in_their_file(path):
    names = [alias.name for node in _imports(path) for alias in node.names]
    assert [name for name in names if name.startswith("_")] == []


def _modules_needed_by(path: Path) -> set[str]:
    needed = set()
    for node in _imports(path):
        needed |= {
            node.module,
            *(f"{node.module}.{alias.name}" for alias in node.names),
        }
    return needed


def test_no_two_files_need_each_other():
    known = {_module_name(path) for path in FILES}
    needs = {_module_name(path): _modules_needed_by(path) & known for path in FILES}
    while leaves := [name for name, needed in needs.items() if not needed]:
        needs = {
            name: needed.difference(leaves)
            for name, needed in needs.items()
            if name not in leaves
        }
    assert needs == {}, "these files import each other in a circle"


# The inner parts must work without the outer ones. Outermost last.
OUTER_PARTS = ["services", "mcp_server", "api"]


@pytest.mark.parametrize(
    ("inner_part", "forbidden"),
    [
        ("core", None),  # nothing else of Datalyst
        *((part, OUTER_PARTS) for part in ("connectors", "metastore", "catalog")),
        ("agent", OUTER_PARTS),
        ("services", ["mcp_server", "api"]),
        ("mcp_server", ["api"]),
    ],
)
def test_inner_parts_do_not_need_outer_ones(inner_part, forbidden):
    needed_parts = {
        (path.name, module.split(".")[1])
        for path in (SOURCE / "datalyst" / inner_part).rglob("*.py")
        for module in _modules_needed_by(path)
        if module.startswith("datalyst.")
    }
    wrong = {
        (file, part)
        for file, part in needed_parts
        if part != inner_part and (forbidden is None or part in forbidden)
    }
    assert wrong == set()
