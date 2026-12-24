"""Configuration.

Two kinds of configuration:

* ``BootSettings``: what a process needs before it can reach the metastore,
  mainly ``DATALYST_METASTORE_URL``, read from the environment or a ``.env``
  file.
* ``Settings``: everything else (LLM provider and keys, retrieval, sync, ...),
  stored in the metastore and edited by admins on the Settings page. Any option
  can be pinned with an environment variable ``DATALYST__<SECTION>__<KEY>``, which
  wins over the stored value and locks the option in the UI.

Effective value precedence: environment variable > metastore > default.
"""

from datalyst.config.boot import BootSettings, get_boot_settings
from datalyst.config.entered_values import LIMITS, check_entered
from datalyst.config.export import HIDDEN, export_env, export_ini
from datalyst.config.markdown import options_markdown
from datalyst.config.option_definition import (
    ENV_PREFIX,
    Option,
    OptionType,
    plain_value,
)
from datalyst.config.options.ai_models import (
    EMBEDDING_PROVIDERS,
    LLM_PROVIDERS,
    VOICE_PROVIDERS,
)
from datalyst.config.options.all_options import (
    OPTIONS,
    OPTIONS_BY_NAME,
    SECTIONS,
    option,
)
from datalyst.config.resolving import (
    Resolved,
    Source,
    env_overrides,
    resolve,
    validate,
)
from datalyst.config.settings import Settings

__all__ = [
    "EMBEDDING_PROVIDERS",
    "ENV_PREFIX",
    "HIDDEN",
    "LIMITS",
    "LLM_PROVIDERS",
    "OPTIONS",
    "OPTIONS_BY_NAME",
    "SECTIONS",
    "VOICE_PROVIDERS",
    "BootSettings",
    "Option",
    "OptionType",
    "Resolved",
    "Settings",
    "Source",
    "check_entered",
    "env_overrides",
    "export_env",
    "export_ini",
    "get_boot_settings",
    "option",
    "options_markdown",
    "plain_value",
    "resolve",
    "validate",
]
