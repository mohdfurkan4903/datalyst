"""One field for each option, by its type."""

from dataclasses import dataclass
from typing import Any

import streamlit as st

from ui.session import as_first_shown
from ui.views.settings.providers import NO_PROVIDER, OWN_SERVERS, provider_name
from ui.views.settings.texts import UNDER_MORE_OPTIONS, label_of

SOURCE_NOTES = {
    "default": "the default is used",
    "metastore": "set here",
    "env": "set there, so locked here",
}
NUMBER_TYPES = ("integer", "number")


@dataclass(frozen=True)
class Entry:
    """What a person entered for an option."""

    option: dict
    value: Any
    is_removed: bool = False  # a saved secret, to be forgotten

    @property
    def is_changed(self) -> bool:
        if self.option["source"] == "env":
            return False
        if self.option["type"] == "secret":
            return bool(self.value)
        entered = None if self.value == "" else self.value
        return entered != self.option["value"]


def arrange(
    section: str, options: list[dict], provider: str | None
) -> tuple[list[dict], list[dict]]:
    """The options to show, and those to keep under "More options"."""
    aside = set(UNDER_MORE_OPTIONS)
    if any(option["key"] == "provider" for option in options):
        is_own_server = provider in OWN_SERVERS
        aside.add(f"{section}.api_key" if is_own_server else f"{section}.base_url")
        if not provider:  # off, or the main model's: nothing more to fill in
            aside |= {f"{section}.model", f"{section}.api_key"}
    others = [option for option in options if option["key"] != "provider"]
    return (
        [option for option in others if option["name"] not in aside],
        [option for option in others if option["name"] in aside],
    )


def draw_fields(options: list[dict], version: int | str) -> list[Entry]:
    """Numbers are short: two in a line, after the other fields."""
    numbers = [option for option in options if option["type"] in NUMBER_TYPES]
    others = [option for option in options if option["type"] not in NUMBER_TYPES]
    entries = [draw_field(option, version) for option in others]
    for start in range(0, len(numbers), 2):
        pair = numbers[start : start + 2]
        for column, option in zip(st.columns(2, vertical_alignment="bottom"), pair):
            with column:
                entries.append(draw_field(option, version))
    return entries


def draw_field(option: dict, version: int | str) -> Entry:
    """A new ``version`` makes the field forget what was typed into it."""
    note = SOURCE_NOTES[option["source"]]
    common = {
        "help": f"{option['description']}\n\n"
        f"Environment variable: `{option['env_var']}` ({note})",
        "disabled": option["source"] == "env",
        "key": f"setting-{option['name']}-{option.get('version', version)}",
    }
    if option["type"] != "secret" and option["source"] != "env":
        first_shown = as_first_shown(common["key"], option["value"])
        option = option | {"value": first_shown}
    label, value = label_of(option), option["value"]
    match option["type"]:
        case "secret":
            return _secret_field(option, label, common)
        case "boolean":
            entered = st.toggle(label, value=bool(value), **common)
        case "integer":
            entered = st.number_input(label, value=int(value), step=1, **common)
        case "number":
            entered = st.number_input(label, value=float(value), **common)
        case _ if option["choices"]:
            entered = _choice_field(option, label, common)
        case _:
            entered = st.text_input(label, value=value or "", **common)
    return Entry(option, entered)


def _secret_field(option: dict, label: str, common: dict) -> Entry:
    is_set = option["is_set"]
    typed = st.text_input(
        label,
        type="password",
        placeholder="Saved; type a new one to replace it" if is_set else "Not set",
        **common,
    )
    can_be_removed = is_set and not common["disabled"]
    is_removed = can_be_removed and st.checkbox(
        f"Remove the saved {label}", key=f"{common['key']}-remove"
    )
    return Entry(option, typed, is_removed)


def _choice_field(option: dict, label: str, common: dict) -> str:
    choices = list(option["choices"])
    if option["default"] is None:
        choices.insert(0, "")
    saved = option["value"] or ""
    if saved and saved not in choices:
        choices.append(saved)
    no_choice = NO_PROVIDER.get(option["section"], "None")
    return st.selectbox(
        label,
        choices,
        index=choices.index(saved),
        format_func=lambda choice: provider_name(choice) if choice else no_choice,
        **common,
    )
