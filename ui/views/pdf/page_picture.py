from io import BytesIO

import streamlit as st
from PIL import Image

from ui.design import written
from ui.session import attempt, client


def show_page(file: dict, pages: list[int], key: str) -> None:
    page = _choose_page(pages, key)
    pictures, quarter_turns = file["pictures"], file["turns"]
    if page not in pictures:
        picture, error = attempt(
            lambda: client().pdfs.page(
                file["name"], file["data"], file["password"], page
            )
        )
        if error is not None:
            st.caption(written(error))
            return
        pictures[page] = picture
    # For a page whose right way up was not found.
    if st.button("Turn the page", icon=":material/rotate_right:", key=f"{key}-turn"):
        quarter_turns[page] = (quarter_turns.get(page, 0) + 1) % 4
    # Pillow turns to the left.
    degrees = -90 * quarter_turns.get(page, 0)
    picture = Image.open(BytesIO(pictures[page]))
    st.image(picture.rotate(degrees, expand=True), width="stretch")


def _choose_page(pages: list[int], key: str) -> int:
    if len(pages) == 1:
        st.caption(f"Page {pages[0]}")
        return pages[0]
    return st.selectbox(
        "Page", pages, format_func=lambda page: f"Page {page}", key=f"{key}-page"
    )
