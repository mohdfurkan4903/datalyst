from collections.abc import Callable
from typing import Any

import streamlit as st

from ui.design import page_title, section, written
from ui.session import attempt, call, client, needed

TABS = {
    "llm": "Model",
    "embeddings": "Search by meaning",
    "agent": "Writing queries",
    "retrieval": "Finding tables",
    "query": "Running queries",
    "describe": "Table descriptions",
    "sync": "Background worker",
    "files": "Uploads",
    "voice": "Voice",
    "memory": "Memory",
    "mcp": "AI tools",
    "auth": "Sign-in",
    "tracing": "Activity records",
}
ABOUT = {
    "llm": "The AI model that answers questions.",
    "embeddings": "Optional. Helps find the right tables in a large database, also "
    "when a question uses other words than the table names.",
    "agent": "How Datalyst turns a question into a query.",
    "retrieval": "How the tables for a question are chosen in a large database.",
    "query": "Limits that protect your databases.",
    "describe": "Datalyst describes tables and columns so questions find them. A "
    "cheaper model can do this work.",
    "sync": "Keeps what Datalyst knows about your databases up to date.",
    "files": "Files people upload to ask about.",
    "voice": "Asking by speaking. Needs a speech-to-text provider.",
    "memory": "What Datalyst remembers within a chat and about each person.",
    "mcp": "Let Claude, ChatGPT and other AI tools ask Datalyst.",
    "auth": "How long people stay signed in.",
    "tracing": "What is kept for the Activity page.",
}
GROUPS = {
    "Answers": ("agent", "retrieval", "query"),
    "Data": ("describe", "sync", "files"),
    "Features": ("voice", "memory", "mcp"),
    "Security and records": ("auth", "tracing"),
}
TESTABLE = {"llm", "describe", "embeddings", "voice"}
LABELS = {
    "provider": "Provider",
    "model": "Model",
    "api_key": "API key",
    "base_url": "Server address",
    "llm.temperature": "Temperature (0 is most consistent)",
    "llm.timeout_seconds": "Time limit for one call (seconds)",
    "llm.max_retries": "Retries after a failed call",
    "describe.enabled": "Describe tables and columns with AI",
    "describe.sample_rows": "Sample rows sent per table",
    "embeddings.columns": "Also search by column (more accurate, uses more calls)",
    "agent.max_attempts": "Attempts to write a working query",
    "agent.rewrite_question": "Complete follow-up questions before answering",
    "retrieval.search_above_tables": "Search only above this many tables",
    "retrieval.top_k": "Tables per question",
    "retrieval.max_tables": "Most tables, with those that join them",
    "retrieval.candidates": "Tables considered by the search",
    "retrieval.select_above": "Let the AI choose above this many",
    "query.timeout_seconds": "Time limit for a query (seconds)",
    "query.max_rows": "Most rows returned",
    "query.pool_min_size": "Connections kept open",
    "query.pool_max_size": "Most connections per database",
    "query.sample_values": "Show the AI example values of columns",
    "sync.batch_size": "Tables read at a time",
    "sync.profile_sample_rows": "Rows sampled per table",
    "sync.profile_max_age_hours": "Sample again after (hours)",
    "sync.poll_interval_seconds": "Look for work every (seconds)",
    "sync.lease_seconds": "Retry stuck work after (seconds)",
    "memory.enabled": "Remember chats and preferences",
    "memory.learn": "Learn from what people say in a chat",
    "memory.turns": "Earlier questions used for a follow-up",
    "memory.max_items": "Most memories per person",
    "voice.enabled": "Let people speak their questions",
    "voice.language": "Language spoken (such as en or hi)",
    "files.dir": "Folder on the server",
    "files.max_upload_mb": "Largest upload (MB)",
    "files.user_uploads": "Let users upload files",
    "files.max_user_sources": "Most uploads per user",
    "files.read_scans": "Read scanned PDFs with the AI model",
    "auth.token_minutes": "Stay signed in for (minutes)",
    "tracing.enabled": "Record how questions are answered",
    "tracing.record_prompts": "Keep the messages sent to the AI",
    "tracing.keep_days": "Keep for (days)",
    "mcp.enabled": "Let AI tools connect",
    "mcp.max_rows": "Most rows sent to a tool",
    "mcp.token_max_days": "Longest token lifetime (days)",
    "mcp.oauth_enabled": "Connect by signing in (OAuth)",
    "mcp.public_url": "Public address of Datalyst",
}
PROVIDERS = {
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "google_genai": "Google Gemini",
    "groq": "Groq",
    "ollama": "Ollama (your own server)",
    "lmstudio": "LM Studio (your own server)",
    "vllm": "vLLM or another OpenAI-compatible server",
    "local": "Your own OpenAI-compatible server",
}
NO_PROVIDER = {
    "embeddings": "Off",
    "describe": "Same as the main model",
    "voice": "Same as the main model",
}
SOURCE_NOTES = {
    "default": "the default is used",
    "metastore": "set here",
    "env": "set there, so locked here",
}
# Shown under "More options": they have good defaults.
MORE = {
    "llm.temperature",
    "llm.timeout_seconds",
    "llm.max_retries",
    "embeddings.columns",
}
PURPOSES = {
    "question": "Answering questions",
    "describe_table": "Describing tables",
    "read_scan": "Reading scanned PDFs",
}
MAIN_SECTIONS = ("llm", "embeddings")


def render() -> None:
    page_title("AI model", "Changes apply within a few seconds.")
    if st.session_state.pop("welcome", False):
        st.success(
            "Your account is ready. Choose the AI model to use, then add your data "
            "under **Data**."
        )
    by_section = _sections()
    main = [name for name in MAIN_SECTIONS if name in by_section]
    if not main:
        return
    for tab, name in zip(st.tabs([TABS[name] for name in main]), main, strict=True):
        with tab:
            _section(name, by_section[name])
    _usage()


def _usage() -> None:
    section(
        "Usage",
        "Calls to AI models in the last 30 days. What they cost depends on your "
        "provider's price per token.",
    )
    used = call(lambda: client().usage())
    if used == []:
        st.caption("Nothing yet.")
    if not used:
        return
    st.dataframe(
        [
            {
                "For": PURPOSES.get(u["purpose"], u["purpose"]),
                "Model": u["model"],
                "Calls": f"{u['calls']:,}",
                "Tokens sent": f"{u['input_tokens']:,}",
                "Tokens received": f"{u['output_tokens']:,}",
            }
            for u in used
        ],
        width="stretch",
        hide_index=True,
    )


def render_advanced() -> None:
    page_title(
        "Advanced",
        "Everything here has a good default: change only what you need. Changes "
        "apply within a few seconds.",
    )
    by_section = _sections()
    if not by_section:
        return
    for group, names in GROUPS.items():
        section(group)
        for name in names:
            if name in by_section:
                with st.expander(TABS[name], key=f"section-{name}"):
                    _section(name, by_section[name])
    section(
        "Export",
        "All options in one file, to keep or to set up another server. Passwords and "
        "keys are left out.",
    )
    _downloads()


def model_ready(options: list[dict]) -> bool:
    """Whether the main model has what it needs: a key, or a server of your own."""
    values = {row["name"]: row for row in options}
    provider = (values.get("llm.provider") or {}).get("value")
    key = values.get("llm.api_key") or {}
    return bool(key.get("is_set")) or provider in KEYLESS_PROVIDERS


def _sections() -> dict[str, list[dict]]:
    by_section: dict[str, list[dict]] = {}
    for row in needed(client().settings):
        by_section.setdefault(row["section"], []).append(row)
    return by_section


def _section(name: str, options: list[dict]) -> None:
    st.caption(ABOUT.get(name, options[0]["section_title"]))
    if any(row["source"] == "env" for row in options):
        st.caption(
            ":material/lock: Options that can't be changed here are set by the "
            "server's environment."
        )
    _section_form(name, options)
    if st.session_state.pop(f"settings-check-{name}", False):
        _test(name)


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
    entered: dict[str, Any] = {}
    removed: list[str] = []
    model, switched = f"{section}.model", False

    def draw(row: dict) -> None:
        name = row["name"]
        if name == model and switched and row["source"] != "env":
            # The old provider's model is no model of the new one.
            row = {**row, "value": None}
            value, remove = _widget(row, f"{revision}-{chosen}")
        else:
            value, remove = _widget(row, revision)
        entered[row["name"]] = value
        if remove:
            removed.append(row["name"])

    # Outside the form: which other fields are needed depends on it.
    rows = {row["name"]: row for row in options}
    provider = rows.get(f"{section}.provider")
    if provider:
        draw(provider)
    chosen = entered.get(f"{section}.provider")
    switched = bool(provider) and (chosen or None) != provider["value"]
    tests = section in TESTABLE and bool(chosen)
    with st.form(f"settings-{section}-{revision}", border=False):
        shown, more = _arrange(section, options, chosen)
        _draw_fields(shown, draw)
        if more:
            with st.expander("More options"):
                _draw_fields(more, draw)
        with st.container(horizontal=True):
            submitted = st.form_submit_button(
                "Save and test" if tests else "Save", type="primary"
            )
            reset_all = st.form_submit_button("Restore defaults", type="tertiary")

    if submitted:
        by_name = {row["name"]: row for row in options}
        changes = {
            name: value
            for name, value in entered.items()
            if _changed(by_name[name], value)
            # The same name typed again is a choice for the new provider.
            or (name == model and switched and by_name[name]["source"] != "env")
        }
        problem, notes = switch_provider(section, by_name, changes, removed)
        if problem:
            st.error(written(problem))
            return
        if not changes and not removed:
            if tests:
                st.session_state[f"settings-check-{section}"] = True
            else:
                st.info("Nothing changed.")
            return
        if _update(options, changes, removed):
            st.session_state[f"settings-check-{section}"] = tests
            _saved(section, " ".join(["Saved.", *notes]))
    if reset_all:
        names = [row["name"] for row in options if row["source"] == "metastore"]
        if _update(options, {}, names):
            _saved(section, "Defaults restored.")
    if message := st.session_state.pop(f"settings-saved-{section}", None):
        st.success(message)


def _arrange(
    section: str, options: list[dict], provider: str | None
) -> tuple[list[dict], list[dict]]:
    """The fields to show, and those to keep under "More options"."""
    own_server = provider in KEYLESS_PROVIDERS or provider == "local"
    aside = set(MORE)
    if f"{section}.provider" in {row["name"] for row in options}:
        if not own_server:
            aside.add(f"{section}.base_url")
        if own_server:
            aside.add(f"{section}.api_key")
        if not provider:  # off, or the main model's: nothing more to fill in
            aside |= {f"{section}.{part}" for part in ("model", "api_key")}
    rest = [row for row in options if row["key"] != "provider"]
    return (
        [row for row in rest if row["name"] not in aside],
        [row for row in rest if row["name"] in aside],
    )


def _draw_fields(rows: list[dict], draw: Callable[[dict], None]) -> None:
    """Numbers are short: two in a line, after the other fields."""
    numbers = [row for row in rows if row["type"] in ("integer", "number")]
    for row in rows:
        if row not in numbers:
            draw(row)
    for start in range(0, len(numbers), 2):
        pair = numbers[start : start + 2]
        for column, row in zip(st.columns(2, vertical_alignment="bottom"), pair):
            with column:
                draw(row)


def _update(options: list[dict], changes: dict, removed: list[str]) -> bool:
    _, error = attempt(lambda: client().update_settings(changes, removed))
    if error is None:
        return True
    for row in options:  # the server knows options by name, people by label
        error = error.replace(row["name"], f"“{_label(row)}”")
    st.error(written(error))
    return False


def _label(row: dict) -> str:
    name = row.get("name", "")
    return (
        LABELS.get(name)
        or LABELS.get(row["key"])
        or row["key"].replace("_", " ").capitalize()
    )


def _saved(section: str, message: str) -> None:
    st.session_state[f"settings-rev-{section}"] += 1
    st.session_state[f"settings-saved-{section}"] = message
    st.rerun()


# Local servers that need no API key.
KEYLESS_PROVIDERS = {"ollama", "lmstudio", "vllm"}


def named(provider: str) -> str:
    return PROVIDERS.get(provider, provider)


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
    if new and model is not None and changes.get(model["name"]) == "":
        return f"Enter the {named(new)} model to use.", []
    notes: list[str] = []
    for row in untouched:
        if row is model and row["value"]:
            if new:
                return (
                    f"Enter the {named(new)} model to use: {row['value']} is a model of "
                    f"{named(old)}."
                ), []
            if row["source"] == "metastore":
                removed.append(row["name"])
        elif row is key and row["is_set"]:
            if new and new not in KEYLESS_PROVIDERS:
                return (
                    f"Enter the API key for {named(new)}, or tick “Remove the saved API "
                    f"key”: the saved key belongs to {named(old)}."
                ), []
            removed.append(row["name"])
            notes.append("The previous provider's API key was removed.")
        elif row is url and row["value"] and row["source"] == "metastore":
            removed.append(row["name"])
            notes.append("The previous provider's server address was cleared.")
    return None, notes


def _widget(row: dict, revision: int | str = 0) -> tuple[Any, bool]:
    locked = row["source"] == "env"
    label = _label(row)
    note = SOURCE_NOTES[row["source"]]
    help_text = (
        f"{row['description']}\n\nEnvironment variable: `{row['env_var']}` ({note})"
    )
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
                format_func=lambda c: (
                    named(c) if c else NO_PROVIDER.get(row["section"], "None")
                ),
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


def _test(section: str) -> None:
    with st.spinner("Checking the connection…"):
        result = call(lambda: client().test_settings(section))
    if not result:
        return
    if result["ok"]:
        st.success(
            f"It works: {written(result['detail'])} ({result['duration_ms']} ms)"
        )
    else:
        st.error(f"It doesn't work yet: {written(result['detail'])}")
