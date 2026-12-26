from collections.abc import Collection
from urllib.parse import urlsplit

from datalyst.config.option_definition import plain_value
from datalyst.config.options.all_options import option
from datalyst.config.settings import Settings
from datalyst.core.exceptions import ConfigurationError

# The most an admin may enter. Checked when saving, not in Settings: a value stored
# before a limit existed must not stop Datalyst from starting.
LIMITS = {
    "llm.max_retries": (10, "each one makes people wait longer"),
    "files.max_upload_mb": (100_000, "100 GB"),
    "auth.token_minutes": (525_600, "one year"),
    "tracing.keep_days": (3650, "ten years"),
    "sync.profile_max_age_hours": (87_600, "ten years"),
    "sync.lease_seconds": (86_400, "one day"),
}


def check_entered(settings: Settings, names: Collection[str]) -> None:
    """Refuse values that are valid on their own but would break Datalyst."""
    problems = []
    for name in names:
        problems += _problems_with_value(settings, name)
    problems += _problems_with_pool_sizes(settings, names)
    if problems:
        raise ConfigurationError(f"Invalid settings: {'; '.join(problems)}")


def _problems_with_value(settings: Settings, name: str) -> list[str]:
    problems = []
    item = option(name)
    value = plain_value(settings, item)
    if name in LIMITS:
        most, reason = LIMITS[name]
        if value > most:
            problems.append(f"{name}: enter {most:,} or less ({reason})")
    if item.key == "base_url" and value and not _is_web_address(value):
        problems.append(
            f"{name}: enter a full address, such as https://llm.example.com/v1"
        )
    return problems


def _problems_with_pool_sizes(settings: Settings, names: Collection[str]) -> list[str]:
    if not {"query.pool_min_size", "query.pool_max_size"} & set(names):
        return []
    smallest, largest = settings.query_pool_min_size, settings.query_pool_max_size
    if smallest <= largest:
        return []
    problem = (
        f"query.pool_min_size ({smallest}) cannot be more "
        f"than query.pool_max_size ({largest})"
    )
    return [problem]


def _is_web_address(value: str) -> bool:
    if any(character.isspace() for character in value):
        return False
    try:
        parts = urlsplit(value)
        return parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:
        return False
