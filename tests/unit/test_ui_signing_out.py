import pytest

from tests.unit.test_ui import FakeClient, _page
from ui.client import ApiError


def _unreachable():
    raise ApiError(0, "The server can't be reached.")


@pytest.mark.parametrize("answer", [None, _unreachable])
def test_signing_out_ends_the_session_at_the_server_and_here(answer):
    def body():
        import streamlit as st

        from ui.session import end_session

        if st.button("Sign out"):
            end_session()

    fake = FakeClient(account__logout=answer)
    test = _page(fake, body).run()
    assert "user" in test.session_state
    test.button[0].click().run()
    assert not test.exception
    assert fake.count("account__logout") == 1
    assert "user" not in test.session_state
