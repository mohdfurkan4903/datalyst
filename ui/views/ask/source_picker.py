from ui.session import pick_source
from ui.views.ask.current_chat import current_chat


def source_picker(sources: list[dict]) -> int | None:
    """The id of the picked source; None for Auto."""
    # Its own widget in each chat: a value left from the chat before would look like
    # a choice of another source, and close this one. The same goes for "Auto" once
    # the chat has a source.
    chat = current_chat()
    key = f"source-{chat['number']}-{chat['settled']}"
    picked = pick_source(sources, key, chat["source"])
    return picked["id"] if picked else None
