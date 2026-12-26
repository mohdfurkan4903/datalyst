import streamlit as st

from ui.design import nothing_yet, row, rows
from ui.removing import asks_first
from ui.session import client, is_admin, needed, succeeded


def show_examples(source: dict) -> None:
    st.caption(
        "Questions with a query that is known to be right. Similar questions are "
        "answered the same way. Save one with “Save as example” under an answer."
    )
    examples = needed(lambda: client().questions.examples(source["id"]))
    if not examples:
        nothing_yet("No examples yet.")
        return
    with rows("examples"):
        for example in examples:
            _show_example(source["id"], example)


def _show_example(source_id: int, example: dict) -> None:
    saved_by = example.get("created_by")
    about = f"Saved by {saved_by}" if saved_by else ""
    with row(f"example-{example['id']}", example["question"], about):
        if is_admin() and _is_deleted(source_id, example["id"]):
            st.rerun()
    st.code(example["sql"], language="sql", wrap_lines=True)


def _is_deleted(source_id: int, example_id: int) -> bool:
    is_clicked = asks_first(
        "Delete",
        "Delete this example? Answers are no longer guided by it.",
        key=f"delete-example-{example_id}",
    )
    return is_clicked and succeeded(
        lambda: client().questions.delete_example(source_id, example_id), "Deleted"
    )
