import streamlit as st

POLICIES = {
    "rows": "Statistics, common values and a few sample rows (best descriptions, and answers in plain English)",
    "stats": "Statistics and common values, no rows. Answers come without a text",
    "names": "Table and column names only, no data. Answers come without a text",
}
DEFAULT_POLICY = "rows"


def policy_choice(current: str = DEFAULT_POLICY, key: str | None = None) -> str:
    return st.radio(
        "What may be sent to the AI model",
        list(POLICIES),
        index=list(POLICIES).index(current),
        format_func=POLICIES.get,
        key=key,
    )
