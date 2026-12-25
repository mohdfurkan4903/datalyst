import streamlit as st


def show_query(query: str, wrap: bool = False) -> None:
    """A query as code: MongoDB's are written as in its JavaScript shell."""
    is_mongodb = query.lstrip().startswith("db.")
    st.code(query, language="javascript" if is_mongodb else "sql", wrap_lines=wrap)
