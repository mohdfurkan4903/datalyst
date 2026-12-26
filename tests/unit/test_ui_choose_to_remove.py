from streamlit.testing.v1 import AppTest


def _page() -> None:
    import streamlit as st

    from ui.removing import choose_to_remove

    left = st.session_state.setdefault("left", {1: "one", 2: "two", 3: "three"})
    chosen = choose_to_remove(
        "Revoke a token", "Token", left, "It stops working at once.", "Revoke", "revoke"
    )
    if chosen is not None:
        del left[chosen]
        st.rerun()


def _left(app: AppTest) -> list[str]:
    return list(app.session_state["left"].values())


def test_nothing_is_removed_before_it_was_chosen():
    app = AppTest.from_function(_page).run()
    assert app.selectbox[0].value is None and app.button[0].disabled


def test_a_second_click_removes_nothing_else():
    app = AppTest.from_function(_page).run()
    app.selectbox[0].set_value(2).run()
    app.button[0].click().run()
    assert _left(app) == ["one", "three"]
    assert app.selectbox[0].value is None and app.button[0].disabled
    app.button[0].click().run()
    assert _left(app) == ["one", "three"] and not app.exception
