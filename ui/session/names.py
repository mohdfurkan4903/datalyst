from collections import Counter

from ui.session.calls import needed
from ui.session.person import current_user
from ui.session.server import client


def user_names() -> dict[int, str]:
    """Who each user id is, for the pages where admins see everyone's rows. People with
    the same name are told apart by their email."""
    users = needed(client().users.all)
    times_used = Counter(user["name"] for user in users)
    return {
        user["id"]: _name_with_email(user)
        if user["name"] and times_used[user["name"]] > 1
        else user["name"] or user["email"]
        for user in users
    }


def _name_with_email(user: dict) -> str:
    return f"{user['name'] or user['email']} ({user['email']})"


def people_by_label(users: list[dict]) -> dict[str, int]:
    """For a list to choose people from: each user's id by what is shown."""
    return {_name_with_email(user): user["id"] for user in users}


def source_label(source: dict) -> str:
    """How a source is named on screen: the personal upload source reads nicely."""
    my_uploads = f"uploads-{current_user().get('id')}"
    if source["kind"] == "files" and source["name"] == my_uploads:
        return "My uploads"
    return source["name"]
