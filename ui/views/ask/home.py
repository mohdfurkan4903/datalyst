import streamlit as st

from ui.design import nothing_yet
from ui.session import attempt, client, is_admin, needed, page_link
from ui.views.ask.current_chat import current_chat, settle_on_source
from ui.views.ask.question_box import question_box
from ui.views.ask.sending import send, send_question_next
from ui.views.ask.source_picker import source_picker
from ui.views.settings import model_ready

EXAMPLES_SHOWN = 3


def show_home(sources: list[dict]) -> None:
    """A new chat: one box, and what it will ask."""
    st.space("large")
    st.title("What do you want to know?", text_alignment="center", anchor=False)
    with st.container():  # inside a container the box stays here, not at the bottom
        request = question_box()
    if request:
        # Drawn again as a chat, with the box at the bottom, before asking.
        send(request)
    if not sources:
        _show_how_to_start()
        return
    with st.container(horizontal=True, horizontal_alignment="center"):
        source_id = source_picker(sources)
    current_chat()["source"] = source_id
    _show_examples(source_id)


def _show_how_to_start() -> None:
    if not is_admin():
        nothing_yet(
            "Attach a CSV, Excel, Parquet or PDF file to start, or ask an admin for "
            "access to a data source."
        )
        return
    has_model = model_ready(needed(client().settings.all))
    with st.container(border=True):
        st.markdown("**Two steps to your first answer**")
        page_link(
            "model",
            "Choose the AI model" + (" (done)" if has_model else ""),
            icon=":material/check_circle:" if has_model else ":material/counter_1:",
        )
        page_link("data", "Add a database or a file", icon=":material/counter_2:")


def _show_examples(source_id: int | None) -> None:
    """Questions to ask with one click."""
    examples = _load_examples(source_id)
    if not examples:
        return
    with st.container(horizontal=True, horizontal_alignment="center"):
        for example in examples[:EXAMPLES_SHOWN]:
            if st.button(example["question"], key=f"suggest-{example['id']}"):
                if source_id is None:  # an example says where it belongs
                    settle_on_source(current_chat(), example["source"]["id"])
                send_question_next(example["question"])
                st.rerun()


def _load_examples(source_id: int | None) -> list[dict]:
    def load() -> list[dict]:
        if source_id is None:
            return client().questions.examples_anywhere(EXAMPLES_SHOWN)
        return client().questions.examples(source_id)

    # Only a nicety: without them the page is still whole.
    examples, _ = attempt(load)
    return examples or []
