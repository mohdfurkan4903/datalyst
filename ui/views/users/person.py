from ui.session import current_user


def name_of(user: dict) -> str:
    return user["name"] or user["email"]


def is_me(user: dict) -> bool:
    return user["id"] == current_user().get("id")
