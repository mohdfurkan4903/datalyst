import logging
import os
import threading
import time
from collections.abc import Mapping
from typing import Any

from datalyst.config import (
    OPTIONS,
    SECTIONS,
    BootSettings,
    Option,
    Resolved,
    Settings,
    check_entered,
    export_env,
    export_ini,
    plain_value,
    resolve,
)
from datalyst.core.exceptions import ConfigurationError
from datalyst.metastore import Metastore
from datalyst.services.configuration.changes import (
    apply_changes,
    refuse_changes_to_environment,
    split_from_defaults,
)
from datalyst.services.configuration.model_checks import check_models

logger = logging.getLogger(__name__)


class ConfigService:
    """Effective settings for this process, reloaded when an admin changes them.

    Every process (API workers, sync workers) checks the metastore's settings
    version at most every ``refresh_seconds`` and rebuilds what depends on it.
    """

    def __init__(
        self,
        metastore: Metastore,
        environ: Mapping[str, str] | None = None,
        refresh_seconds: float = 3.0,
    ) -> None:
        self._metastore = metastore
        self._environ = os.environ if environ is None else environ
        self._refresh_seconds = refresh_seconds
        self._lock = threading.Lock()
        self._version = -1
        self._last_check = 0.0
        self._stored: dict[str, Any] = {}
        self._resolved: Resolved | None = None

    def current(self) -> Settings:
        return self.resolved().settings

    def resolved(self) -> Resolved:
        self.refresh()
        assert self._resolved is not None
        return self._resolved

    def version(self) -> int:
        self.refresh()
        return self._version

    def refresh(self, force: bool = False) -> bool:
        """Reload if the stored settings changed; True when they did."""
        with self._lock:
            if not force and self._was_checked_just_now():
                return False
            self._last_check = time.monotonic()
            version = self._metastore.settings.version()
            is_first_load = self._resolved is None
            if version == self._version and not is_first_load:
                return False
            stored = self._metastore.settings.values()
            try:
                self._resolved = resolve(stored, self._environ)
            except ConfigurationError:
                if is_first_load:
                    raise
                logger.exception(
                    "Stored settings are invalid; keeping the previous ones"
                )
                return False
            self._stored, self._version = stored, version
        if is_first_load:
            return False
        logger.info("Settings changed (version %d)", version)
        return True

    def _was_checked_just_now(self) -> bool:
        age = time.monotonic() - self._last_check
        return self._resolved is not None and age < self._refresh_seconds

    def describe(self) -> list[dict[str, Any]]:
        resolved = self.resolved()
        return [_describe_option(item, resolved) for item in OPTIONS]

    def update(
        self,
        values: Mapping[str, Any],
        reset: list[str] | None = None,
        user_id: int | None = None,
    ) -> Resolved:
        """Save changed settings; values equal to the default are reset to it."""
        reset = reset or []
        names = [*values, *reset]
        self.refresh(force=True)
        refuse_changes_to_environment(names, self.resolved().sources)

        changed = resolve(apply_changes(self._stored, values, reset), self._environ)
        check_entered(changed.settings, names)
        check_models(changed.settings, values)

        to_save, defaults = split_from_defaults(changed.settings, values)
        self._metastore.settings.save(to_save, {*reset, *defaults}, user_id)
        self.refresh(force=True)
        return self.resolved()

    def export(
        self,
        file_format: str = "ini",
        *,
        section: str | None = None,
        include_descriptions: bool = True,
        include_sources: bool = False,
        include_secrets: bool = False,
        boot: BootSettings | None = None,
    ) -> str:
        resolved = self.resolved()
        if file_format == "env":
            return export_env(resolved, include_secrets=include_secrets)
        if file_format != "ini":
            raise ConfigurationError("Format must be 'ini' or 'env'.")
        return export_ini(
            resolved,
            section=section,
            include_descriptions=include_descriptions,
            include_sources=include_sources,
            include_secrets=include_secrets,
            boot=boot,
        )


def _describe_option(item: Option, resolved: Resolved) -> dict[str, Any]:
    value = plain_value(resolved.settings, item)
    return {
        "name": item.name,
        "section": item.section,
        "section_title": SECTIONS[item.section],
        "key": item.key,
        "type": item.type.value,
        "description": item.description,
        "choices": list(item.choices),
        "default": None if item.secret else item.default,
        "value": None if item.secret else value,
        "is_set": value not in (None, ""),
        "source": resolved.sources[item.name].value,
        "env_var": item.env_var,
    }
