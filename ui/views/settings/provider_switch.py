from dataclasses import dataclass, field
from typing import Any

from ui.views.settings.providers import KEYLESS_PROVIDERS, provider_name


@dataclass(frozen=True)
class ProviderSwitch:
    """What choosing another provider means for the old one's other options."""

    problem: str | None = None  # to show instead of saving
    cleared: list[str] = field(default_factory=list)  # options of the old provider
    notes: list[str] = field(default_factory=list)


def switch_provider(
    section: str,
    options: dict[str, dict],
    changes: dict[str, Any],
    removed: list[str],
) -> ProviderSwitch:
    """Keep the new provider from getting the old one's model, key or address."""
    provider = options.get(f"{section}.provider")
    if provider is None or provider["name"] not in changes:
        return ProviderSwitch()
    new = changes[provider["name"]] or ""
    new_name = provider_name(new)
    old_name = provider_name(provider["value"] or "the previous provider")
    model = options.get(f"{section}.model")
    key = options.get(f"{section}.api_key")
    address = options.get(f"{section}.base_url")

    def is_left_over(option: dict | None) -> bool:
        return (
            option is not None
            and option["source"] != "env"
            and option["name"] not in changes
            and option["name"] not in removed
        )

    if new and model is not None and changes.get(model["name"]) == "":
        return ProviderSwitch(f"Enter the {new_name} model to use.")

    cleared, notes = [], []
    if is_left_over(model) and model["value"]:
        if new:
            return ProviderSwitch(
                f"Enter the {new_name} model to use: {model['value']} is a model of "
                f"{old_name}."
            )
        if model["source"] == "metastore":
            cleared.append(model["name"])
    if is_left_over(key) and key["is_set"]:
        if new and new not in KEYLESS_PROVIDERS:
            return ProviderSwitch(
                f"Enter the API key for {new_name}, or tick “Remove the saved API "
                f"key”: the saved key belongs to {old_name}."
            )
        cleared.append(key["name"])
        notes.append("The previous provider's API key was removed.")
    if is_left_over(address) and address["value"] and address["source"] == "metastore":
        cleared.append(address["name"])
        notes.append("The previous provider's server address was cleared.")
    return ProviderSwitch(None, cleared, notes)
