from ui.session.calls import needed
from ui.session.person import current_user
from ui.session.server import client


def user_names() -> dict[int, str]:
    """Who each user id is, for the pages where admins see everyone's rows."""
    users = needed(client().users.all)
    return {user["id"]: user["name"] or user["email"] for user in users}


def source_label(source: dict) -> str:
    """How a source is named on screen: the personal upload source reads nicely."""
    my_uploads = f"uploads-{current_user().get('id')}"
    if source["kind"] == "files" and source["name"] == my_uploads:
        return "My uploads"
    return source["name"]
