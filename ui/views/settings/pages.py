import streamlit as st

from ui.design import page_title, section
from ui.session import call, client, needed
from ui.views.settings.answers import show_answers
from ui.views.settings.section import show_section
from ui.views.settings.texts import ADVANCED_SECTIONS, MAIN_SECTIONS, TITLES

PURPOSES = {
    "question": "Answering questions",
    "describe_table": "Describing tables",
    "describe_in_words": "Sorting what admins say",
    "read_scan": "Reading scanned PDFs",
}


def render() -> None:
    page_title("AI model", "Changes apply within a few seconds.")
    if st.session_state.pop("welcome", False):
        st.success(
            "Your account is ready. Choose the AI model to use, then add your data "
            "under **Data**."
        )
    if problem := st.session_state.pop("setup_problem", None):
        st.error(problem)
    options = _options_by_section()
    names = [name for name in MAIN_SECTIONS if name in options]
    if not names:
        return
    tabs = st.tabs([TITLES[name] for name in names])
    for tab, name in zip(tabs, names, strict=True):
        with tab:
            if name == "answers":
                show_answers(options[name])
            else:
                show_section(name, options[name])
    _usage()


def render_advanced() -> None:
    page_title(
        "Advanced",
        "Everything here has a good default: change only what you need. Changes "
        "apply within a few seconds.",
    )
    options = _options_by_section()
    if not options:
        return
    for group, names in ADVANCED_SECTIONS.items():
        section(group)
        for name in names:
            if name in options:
                with st.expander(TITLES[name], key=f"section-{name}"):
                    show_section(name, options[name])
    section(
        "Export",
        "All options in one file, to keep or to set up another server. Passwords and "
        "keys are left out.",
    )
    _downloads()


def _options_by_section() -> dict[str, list[dict]]:
    by_section: dict[str, list[dict]] = {}
    for option in needed(client().settings.all):
        by_section.setdefault(option["section"], []).append(option)
    return by_section


def _usage() -> None:
    section(
        "Usage",
        "Calls to AI models in the last 30 days. What they cost depends on your "
        "provider's price per token.",
    )
    models = call(lambda: client().activity.usage())
    if models == []:
        st.caption("Nothing yet.")
    if not models:
        return
    st.dataframe(
        [
            {
                "For": PURPOSES.get(used["purpose"], used["purpose"]),
                "Model": used["model"],
                "Calls": f"{used['calls']:,}",
                "Tokens sent": f"{used['input_tokens']:,}",
                "Tokens received": f"{used['output_tokens']:,}",
            }
            for used in models
        ],
        width="stretch",
        hide_index=True,
    )


def _downloads() -> None:
    left, right, _ = st.columns([1, 1, 2])
    ini = call(lambda: client().settings.export("ini"))
    env = call(lambda: client().settings.export("env"))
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
