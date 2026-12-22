from typing import Any

import streamlit as st

from ui.session import attempt, call, client

TABS = {
    "llm": "Model",
    "describe": "Descriptions",
    "embeddings": "Embeddings",
    "agent": "Answers",
    "retrieval": "Retrieval",
    "query": "Queries",
    "sync": "Worker",
    "auth": "Sign-in",
    "tracing": "Tracing",
    "mcp": "AI tools",
    "voice": "Voice",
    "memory": "Memory",
    "files": "Files",
}
TESTABLE = {"llm", "describe", "embeddings", "voice"}
LABELS = {
    "api_key": "API key",
    "base_url": "Base URL",
    "top_k": "Tables per question",
    "dir": "Folder",
    "max_upload_mb": "Largest upload (MB)",
    "user_uploads": "Let users upload files",
    "max_user_sources": "Most uploads per user",
    "token_minutes": "Sign-in length (minutes)",
    "token_max_days": "Longest token lifetime (days)",
    "oauth_enabled": "Connect by signing in (OAuth)",
    "public_url": "Public address",
    "pool_min_size": "Connections kept open",
    "pool_max_size": "Most connections",
    "max_items": "Most memories per user",
}
SOURCE_NOTES = {
    "default": "default",
    "metastore": "set here",
    "env": "set by environment variable",
}


MAIN_SECTIONS = ("llm", "embeddings")


def render() -> None:
    st.title("AI model")
    if st.session_state.pop("welcome", False):
        st.success(
            "Datalyst is set up. Choose the AI model and add its API key, then add "
            "a database under **Data**."
        )
    by_section = _sections()
    main = [name for name in MAIN_SECTIONS if name in by_section]
    if not main:
        return
    for tab, section in zip(
        st.tabs([TABS.get(name, name) for name in main]), main, strict=True
    ):
        with tab:
            _section(section, by_section[section])


def render_advanced() -> None:
    st.title("Advanced")
    by_section = _sections()
    if not by_section:
        return
    st.caption(
        "Changes apply within a few seconds, with no restart. An option set by "
        "an environment variable (`DATALYST__SECTION__KEY`) is locked here."
    )
    for section, options in by_section.items():
        if section not in MAIN_SECTIONS:
            with st.expander(TABS.get(section, section), key=f"section-{section}"):
                _section(section, options)
    st.subheader("Export")
    _downloads()


def _sections() -> dict[str, list[dict]]:
    by_section: dict[str, list[dict]] = {}
    for row in call(client().settings) or []:
        by_section.setdefault(row["section"], []).append(row)
    return by_section


def _section(section: str, options: list[dict]) -> None:
    st.caption(options[0]["section_title"])
    _section_form(section, options)
    if section in TESTABLE:
        _test_button(section)


def _downloads() -> None:
    left, right, _ = st.columns([1, 1, 2])
    ini = call(lambda: client().export_settings("ini"))
    env = call(lambda: client().export_settings("env"))
    if ini is not None:
        left.download_button(
            "Download config",
            ini,
            file_name="datalyst.cfg",
            mime="text/plain",
            help="Every option with its value and where it comes from. "
            "Secrets are hidden.",
            width="stretch",
        )
    if env is not None:
        right.download_button(
            "Download .env",
            env,
            file_name="datalyst.env",
            mime="text/plain",
            help="The options changed from their defaults, as DATALYST__* variables. "
            "Secrets are left out.",
            width="stretch",
        )


def _section_form(section: str, options: list[dict]) -> None:
    # Widgets keep what they showed before a save unless their key changes, so
    # every save bumps the revision and the form reloads the saved values.
    revision = st.session_state.setdefault(f"settings-rev-{section}", 0)
    with st.form(f"settings-{section}-{revision}", border=False):
        entered: dict[str, Any] = {}
        removed: list[str] = []
        for row in options:
            value, remove = _widget(row, revision)
            entered[row["name"]] = value
            if remove:
                removed.append(row["name"])
        save, reset = st.columns([1, 1])
        submitted = save.form_submit_button("Save", type="primary", width="stretch")
        reset_all = reset.form_submit_button(
            "Reset section to defaults", width="stretch"
        )

    if submitted:
        by_name = {row["name"]: row for row in options}
        changes = {
            name: value
            for name, value in entered.items()
            if _changed(by_name[name], value)
        }
        problem, notes = switch_provider(section, by_name, changes, removed)
        if problem:
            st.error(problem)
            return
        if not changes and not removed:
            st.info("Nothing changed.")
            return
        if _update(options, changes, removed):
            _saved(section, " ".join(["Settings saved.", *notes]))
    if reset_all:
        names = [row["name"] for row in options if row["source"] == "metastore"]
        if _update(options, {}, names):
            _saved(section, "Section reset.")
    if message := st.session_state.pop(f"settings-saved-{section}", None):
        st.success(message)


def _update(options: list[dict], changes: dict, removed: list[str]) -> bool:
    _, error = attempt(lambda: client().update_settings(changes, removed))
    if error is None:
        return True
    for row in options:  # the server knows options by name, people by label
        error = error.replace(row["name"], f"“{_label(row)}”")
    st.error(error)
    return False


def _label(row: dict) -> str:
    return LABELS.get(row["key"], row["key"].replace("_", " ").capitalize())


def _saved(section: str, message: str) -> None:
    st.session_state[f"settings-rev-{section}"] += 1
    st.session_state[f"settings-saved-{section}"] = message
    st.rerun()


# Local servers that need no API key.
KEYLESS_PROVIDERS = {"ollama", "lmstudio", "vllm"}


def switch_provider(
    section: str, rows: dict[str, dict], changes: dict[str, Any], removed: list[str]
) -> tuple[str | None, list[str]]:
    """Keep a provider change from reusing the old provider's model, key or URL.

    Returns an error to show instead of saving, or notes on what was cleared.
    Adds the clean-up to ``removed``."""
    name = f"{section}.provider"
    provider = rows.get(name)
    if provider is None or name not in changes:
        return None, []
    old = provider["value"] or "the previous provider"
    new = changes[name] or ""
    model, key, url = (
        rows.get(f"{section}.{part}") for part in ("model", "api_key", "base_url")
    )
    untouched = [
        row
        for row in (model, key, url)
        if row is not None
        and row["source"] != "env"
        and row["name"] not in changes
        and row["name"] not in removed
    ]
    notes: list[str] = []
    for row in untouched:
        if row is model and row["value"]:
            if new:
                return (
                    f"Enter the {new} model to use: {row['value']} is a model of {old}."
                ), []
            if row["source"] == "metastore":
                removed.append(row["name"])
        elif row is key and row["is_set"]:
            if new and new not in KEYLESS_PROVIDERS:
                return (
                    f"Enter the API key for {new}, or tick “Remove the saved API "
                    f"key”: the saved key belongs to {old}."
                ), []
            removed.append(row["name"])
            notes.append("The previous provider's API key was removed.")
        elif row is url and row["value"] and row["source"] == "metastore":
            removed.append(row["name"])
            notes.append("The previous provider's base URL was cleared.")
    return None, notes


def _widget(row: dict, revision: int = 0) -> tuple[Any, bool]:
    locked = row["source"] == "env"
    label = _label(row)
    note = SOURCE_NOTES[row["source"]]
    help_text = f"{row['description']}\n\nEnvironment variable: `{row['env_var']}` · now: {note}"
    key = f"setting-{row['name']}-{revision}"
    kind, value = row["type"], row["value"]

    if kind == "secret":
        placeholder = (
            "Saved; type a new one to replace it" if row["is_set"] else "Not set"
        )
        typed = st.text_input(
            label,
            type="password",
            placeholder=placeholder,
            help=help_text,
            disabled=locked,
            key=key,
        )
        remove = False
        if row["is_set"] and not locked:
            remove = st.checkbox(f"Remove the saved {label}", key=f"{key}-remove")
        return typed, remove
    if kind == "boolean":
        return st.toggle(
            label, value=bool(value), help=help_text, disabled=locked, key=key
        ), False
    if kind == "integer":
        return (
            st.number_input(
                label,
                value=int(value),
                step=1,
                help=help_text,
                disabled=locked,
                key=key,
            ),
            False,
        )
    if kind == "number":
        return (
            st.number_input(
                label, value=float(value), help=help_text, disabled=locked, key=key
            ),
            False,
        )
    if row["choices"]:
        optional = row["default"] is None
        choices = ([""] if optional else []) + list(row["choices"])
        if value and value not in choices:
            choices.append(value)
        return (
            st.selectbox(
                label,
                choices,
                index=choices.index(value or ""),
                format_func=lambda c: c or "(none)",
                help=help_text,
                disabled=locked,
                key=key,
            ),
            False,
        )
    return (
        st.text_input(
            label, value=value or "", help=help_text, disabled=locked, key=key
        ),
        False,
    )


def _changed(row: dict, entered: Any) -> bool:
    if row["source"] == "env":
        return False
    if row["type"] == "secret":
        return bool(entered)
    return (entered if entered != "" else None) != row["value"]


def _test_button(section: str) -> None:
    if st.button("Test connection", key=f"test-{section}"):
        with st.spinner("Calling the model..."):
            result = call(lambda: client().test_settings(section))
        if not result:
            return
        if result["ok"]:
            st.success(f"Works: {result['detail']} ({result['duration_ms']} ms)")
        else:
            st.error(result["detail"])
