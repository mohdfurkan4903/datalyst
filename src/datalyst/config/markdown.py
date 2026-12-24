from typing import Any

from datalyst.config.entered_values import LIMITS
from datalyst.config.option_definition import Option
from datalyst.config.options.all_options import OPTIONS, SECTIONS
from datalyst.config.settings import Settings


def options_markdown() -> str:
    """Every option as Markdown tables, for docs/settings.md."""
    lines: list[str] = []
    for section, title in SECTIONS.items():
        lines += [f"### {title}", "", "| Variable | Default | What it does |"]
        lines.append("|---|---|---|")
        lines += [_table_row(item) for item in OPTIONS if item.section == section]
        lines.append("")
    return "\n".join(lines)


def _table_row(item: Option) -> str:
    about = item.description
    if item.choices:
        choices = ", ".join(f"`{choice}`" for choice in item.choices)
        about += f" One of: {choices}."
    if allowed := _allowed_range(item):
        about += f" Allowed: {allowed}."
    return f"| `{item.env_var}` | {_default_as_code(item.default)} | {about} |"


def _default_as_code(default: Any) -> str:
    if default is None:
        return "–"
    return f"`{str(default).lower() if isinstance(default, bool) else default}`"


def _allowed_range(item: Option) -> str:
    more_than = _bound(item, "gt")
    least = _bound(item, "ge")
    most = LIMITS[item.name][0] if item.name in LIMITS else _bound(item, "le")
    if more_than is not None:
        low = f"more than {more_than}"
        return low if most is None else f"{low}, up to {most}"
    if least is None:
        return ""
    return f"{least} or more" if most is None else f"{least} to {most}"


def _bound(item: Option, rule_name: str) -> float | None:
    """The number in ``Field(gt=...)``, ``Field(ge=...)`` or ``Field(le=...)``."""
    for rule in Settings.model_fields[item.field].metadata:
        bound = getattr(rule, rule_name, None)
        if bound is not None:
            return bound
    return None
