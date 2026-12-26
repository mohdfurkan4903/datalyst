"""The list of chats beside the page reaches all of them."""

from ui.client.chats import Chats


class Server:
    def __init__(self, chats: int) -> None:
        self.chats = list(range(chats))
        self.asked = 0

    def get(self, path, params):
        self.asked += 1
        size = min(params["limit"], 200)
        return self.chats[params["offset"] : params["offset"] + size]


def test_more_chats_than_the_api_gives_at_once():
    server = Server(450)
    assert Chats(server).all(401) == list(range(401))
    assert Chats(server).all(601) == list(range(450))


def test_few_chats_take_one_request():
    server = Server(200)
    assert len(Chats(server).all(200)) == 200
    assert server.asked == 1


def test_show_more_goes_on_after_the_first_two_hundred():
    from streamlit.testing.v1 import AppTest

    def page():
        import streamlit as st

        from ui.sidebar import chat_list, chats_needed

        chats = [{"id": n, "title": f"Chat {n}"} for n in range(450)]
        chat_list(st.sidebar, chats[: chats_needed()], None)

    test = AppTest.from_function(page, default_timeout=30).run()

    def shown():
        return sum(b.label.startswith("Chat ") for b in test.button)

    counts = [shown()]
    while more := [b for b in test.button if b.label == "Show more"]:
        more[0].click().run()
        counts.append(shown())
    assert counts == [30, 200, 400, 450]
