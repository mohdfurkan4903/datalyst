from typing import Any

import streamlit as st

from ui.design import plain, written
from ui.session import attempt, call, client
from ui.speech import preview_speaker, speak
from ui.views.settings.fields import Entry, arrange, draw_field, draw_fields
from ui.views.settings.provider_switch import switch_provider
from ui.views.settings.texts import ABOUT, label_of

SAMPLE = "This is how answers sound. Sales went up by 12% to $4.2 million."
TESTABLE_SECTIONS = {"llm", "describe", "embeddings", "voice", "reading"}


def show_section(section: str, options: list[dict]) -> None:
    st.caption(ABOUT.get(section, options[0]["section_title"]))
    if any(option["source"] == "env" for option in options):
        st.caption(
            ":material/lock: Options that can't be changed here are set by the "
            "server's environment."
        )
    section_form(section, options)
    if st.session_state.pop(f"settings-check-{section}", False):
        _test(section)


def section_form(section: str, options: list[dict]) -> None:
    # Widgets keep what they showed before a save unless their key changes, so
    # every save bumps the version and the form reloads the saved values.
    version = st.session_state.setdefault(f"settings-rev-{section}", 0)
    entries: list[Entry] = []
    provider = None
    must_choose_model = False
    # Outside the form: which other fields are needed depends on it.
    for option in options:
        if option["name"] == f"{section}.provider":
            entry = draw_field(option, version)
            entries.append(entry)
            provider = entry.value
            must_choose_model = (provider or None) != option["value"]

    can_test = section in TESTABLE_SECTIONS and (bool(provider) or _reads(options))
    with st.form(f"settings-{section}-{version}", border=False):
        fields = options
        if must_choose_model:
            fields = _for_new_provider(section, options, f"{version}-{provider}")
        shown, more = arrange(section, fields, provider)
        entries += draw_fields(shown, version)
        if more:
            with st.expander("More options"):
                entries += draw_fields(more, version)
        with st.container(horizontal=True):
            is_submitted = st.form_submit_button(
                "Save and test" if can_test else "Save", type="primary"
            )
            is_preview = _reads(options) and st.form_submit_button("Play this voice")
            is_reset = st.form_submit_button("Restore defaults", type="tertiary")

    if is_submitted:
        _save(section, options, entries, must_choose_model, can_test)
    elif is_preview:
        _preview(entries)
    elif is_reset:
        st.session_state[f"settings-restore-{section}"] = True
    elif message := st.session_state.pop(f"settings-saved-{section}", None):
        st.success(message)
    if st.session_state.get(f"settings-restore-{section}"):
        _confirm_restoring(section, options)


def _preview(entries: list[Entry]) -> None:
    [entry] = [each for each in entries if each.option["name"] == "reading.speaker"]
    with st.spinner("Asking the voice…"):
        is_playing = preview_speaker(SAMPLE, entry.value)
    if is_playing and entry.is_changed:
        st.caption("Save to use this voice for everyone.")


def _reads(options: list[dict]) -> bool:
    """Whether there is a natural voice to test."""
    values = {option["name"]: option["value"] for option in options}
    return bool(values.get("reading.enabled") and values.get("reading.url"))


def _confirm_restoring(section: str, options: list[dict]) -> None:
    """Asked first, as a removed key can't be brought back."""
    set_here = [option for option in options if option["source"] == "metastore"]
    if not set_here:
        del st.session_state[f"settings-restore-{section}"]
        st.info("Everything here is at its default already.")
        return
    names = ", ".join(plain(label_of(option)) for option in set_here)
    st.warning(f"This removes what is saved here: {names}. It can't be undone.")
    with st.container(horizontal=True):
        is_confirmed = st.button("Remove and restore", key=f"restore-{section}")
        is_kept = st.button("Keep", type="tertiary", key=f"keep-{section}")
    if is_confirmed or is_kept:
        del st.session_state[f"settings-restore-{section}"]
    if is_confirmed and _send(options, {}, [option["name"] for option in set_here]):
        _reload(section, "Defaults restored.")
    if is_kept:
        st.rerun()


def _for_new_provider(section: str, options: list[dict], version: str) -> list[dict]:
    """The old provider's model and address are none of the new one: they are empty, so
    that typing them again means to keep them. A key typed for it is forgotten too."""
    old = {f"{section}.model", f"{section}.base_url", f"{section}.api_key"}
    return [
        option | {"value": None, "version": version}
        if option["name"] in old and option["source"] != "env"
        else option
        for option in options
    ]


def _save(
    section: str,
    options: list[dict],
    entries: list[Entry],
    must_choose_model: bool,
    can_test: bool,
) -> None:
    # The same model typed again is a choice for the new provider.
    chosen_anew = f"{section}.model" if must_choose_model else None
    changes = {
        entry.option["name"]: entry.value
        for entry in entries
        if entry.is_changed
        or (entry.option["name"] == chosen_anew and entry.option["source"] != "env")
    }
    removed = [entry.option["name"] for entry in entries if entry.is_removed]
    by_name = {option["name"]: option for option in options}
    switch = switch_provider(section, by_name, changes, removed)
    removed += switch.cleared
    if switch.problem:
        st.error(written(switch.problem))
    elif changes or removed:
        if _send(options, changes, removed):
            st.session_state[f"settings-check-{section}"] = can_test
            _reload(section, " ".join(["Saved.", *switch.notes]))
    elif can_test:
        st.session_state[f"settings-check-{section}"] = True
    else:
        st.info("Nothing changed.")


def _send(options: list[dict], changes: dict[str, Any], removed: list[str]) -> bool:
    _, error = attempt(lambda: client().settings.update(changes, removed))
    if error is None:
        return True
    for option in options:  # the server knows options by name, people by label
        error = error.replace(option["name"], f"“{label_of(option)}”")
    st.error(written(error))
    return False


def _reload(section: str, message: str) -> None:
    st.session_state[f"settings-rev-{section}"] += 1
    st.session_state[f"settings-saved-{section}"] = message
    st.rerun()


def _test(section: str) -> None:
    with st.spinner("Checking the connection…"):
        result = call(lambda: client().settings.test(section))
    if not result:
        return
    detail = written(result["detail"])
    if result["ok"]:
        st.success(f"It works: {detail} ({result['duration_ms']} ms)")
        if section == "reading":
            speak(SAMPLE)
    else:
        st.error(f"It doesn't work yet: {detail}")
