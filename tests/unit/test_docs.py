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
def test_settings_exist(guide):
    text = guide.read_text(encoding="utf-8")
    known = {option.name for option in OPTIONS}
    sections = "|".join({name.split(".")[0] for name in known})
    named = set(re.findall(rf"`((?:{sections})\.[a-z_]+)`", text))
    pinned = re.findall(r"DATALYST__([A-Z_]+?)__([A-Z_]+)", text)
    named |= {f"{section}.{key}".lower() for section, key in pinned}
    assert named <= known


def test_settings_page_is_current():
    """Refresh it with ``datalyst config options --markdown``."""
    page = (ROOT / "docs/settings.md").read_text(encoding="utf-8")
    assert page.endswith(options_markdown())


def test_one_version_everywhere():
    import tomllib

    import datalyst

    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["version"] == datalyst.__version__
