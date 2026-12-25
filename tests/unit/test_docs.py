"""The guides name files, headings and settings that exist."""

import re
from pathlib import Path

import pytest

from datalyst.config import OPTIONS, options_markdown

ROOT = Path(__file__).parents[2]
GUIDES = [
    ROOT / "README.md",
    ROOT / "AGENTS.md",
    ROOT / "CONTRIBUTING.md",
    ROOT / "evals/README.md",
    *sorted((ROOT / "docs").glob("*.md")),
]


def _anchors(guide: Path) -> set[str]:
    headings = re.findall(r"^#+ (.+)$", guide.read_text(encoding="utf-8"), re.MULTILINE)
    return {
        re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")
        for heading in headings
    }


@pytest.mark.parametrize("guide", GUIDES, ids=lambda g: g.name)
def test_links_lead_somewhere(guide):
    text = guide.read_text(encoding="utf-8")
    for link in re.findall(r"\]\((?!https?:)([^)]+)\)", text):
        path, _, anchor = link.partition("#")
        target = (guide.parent / path) if path else guide
        assert target.exists(), link
        if anchor:
            assert anchor in _anchors(target), link


@pytest.mark.parametrize("guide", GUIDES, ids=lambda g: g.name)
def test_named_files_exist(guide):
    """Not those in ``deploy``: some are made by whoever installs Datalyst."""
    text = guide.read_text(encoding="utf-8")
    paths = re.findall(r"`((?:src|ui|tests|docs|evals|\.github)/[\w./*-]*[\w*])`", text)
    assert [path for path in paths if not list(ROOT.glob(path))] == []


@pytest.mark.parametrize("guide", GUIDES, ids=lambda g: g.name)
def test_settings_exist(guide):
    text = guide.read_text(encoding="utf-8")
    known = {option.name for option in OPTIONS}
    sections = "|".join({name.split(".")[0] for name in known})
    named = set(re.findall(rf"`((?:{sections})\.[a-z_]+)`", text))
    pinned = re.findall(r"DATALYST__([A-Z_]+?)__([A-Z_]+)", text)
    named |= {f"{section}.{key}".lower() for section, key in pinned}
    assert named <= known


@pytest.mark.parametrize("guide", GUIDES, ids=lambda g: g.name)
def test_tables_are_in_one_piece(guide):
    """A row after an empty line is no longer part of its table."""
    for part in guide.read_text(encoding="utf-8").split("\n\n"):
        if part.startswith("|"):
            assert re.match(r"\|.+\n\|[-| :]+(\n|$)", part), part[:80]


def test_settings_page_is_current():
    """Refresh it with ``datalyst config options --markdown``."""
    page = (ROOT / "docs/settings.md").read_text(encoding="utf-8")
    assert page.endswith(options_markdown())


def test_one_version_everywhere():
    import tomllib

    import datalyst

    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["version"] == datalyst.__version__


def test_every_api_route_is_documented():
    from datalyst.api import create_app

    page = (ROOT / "docs/api.md").read_text(encoding="utf-8")
    documented = set(
        re.findall(r"^\| `([A-Z]+ /[^`]*)`", page, re.MULTILINE),
    )
    routes = {
        f"{method.upper()} {path}"
        for path, methods in create_app().openapi()["paths"].items()
        for method in methods
    }
    assert documented == routes


def test_every_command_is_documented():
    from datalyst.cli import app, config_app

    page = (ROOT / "docs/api.md").read_text(encoding="utf-8")
    documented = set(
        re.findall(r"^\| `datalyst ([a-z -]+?)(?: <.*)?`", page, re.MULTILINE)
    )
    names = {c.name or c.callback.__name__ for c in app.registered_commands}
    names |= {f"config {c.name}" for c in config_app.registered_commands}
    assert documented == names


def test_every_variable_is_documented():
    """Those read by the code, and those in the compose files."""
    page = (ROOT / "docs/settings.md").read_text(encoding="utf-8")
    code = "".join(
        path.read_text(encoding="utf-8")
        for folder in ("src", "ui")
        for path in (ROOT / folder).rglob("*.py")
    )
    used = set(re.findall(r'(?:getenv|environ\.get)\(\s*"([A-Z_]+)"', code))
    used |= set(re.findall(r'= "(DATALYST_[A-Z]+(?:_[A-Z]+)*)"$', code, re.MULTILINE))
    for name in ("compose.yaml", "compose.own-proxy.yaml", ".env.example"):
        text = (ROOT / "deploy" / name).read_text(encoding="utf-8")
        used |= set(re.findall(r"\$\{([A-Z_]+)", text))
        used |= set(re.findall(r"^([A-Z_]+)=", text, re.MULTILINE))
    # Python's own, for certificates; and the second name of one that is there.
    used -= {"SSL_CERT_FILE", "SSL_CERT_DIR", "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"}
    assert {name for name in used if f"`{name}`" not in page} == set()


def test_every_test_and_eval_variable_is_documented():
    pages = "".join(
        (ROOT / page).read_text(encoding="utf-8")
        for page in ("CONTRIBUTING.md", "evals/README.md")
    )
    code = "".join(
        path.read_text(encoding="utf-8")
        for folder in ("tests", "evals")
        for path in (ROOT / folder).rglob("*.py")
    )
    used = set(re.findall(r'"(DATALYST_(?:TEST|EVAL)_[A-Z_]+)"', code))
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    used |= set(re.findall(r"\$\{([A-Z_]+)", compose))
    assert used
    assert {name for name in used if f"`{name}`" not in pages} == set()
