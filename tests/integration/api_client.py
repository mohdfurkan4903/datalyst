"""Helpers for tests that talk to the API through its HTTP client."""

from tests.unit.fakes import RecordingLLM

ADMIN_PASSWORD = "admin-password-123"
ANALYST_PASSWORD = "analyst-password-123"


class Replies:
    def __init__(self) -> None:
        self.queue: list[str] = []
        self.llm = RecordingLLM()

    def __call__(self, *replies: str) -> None:
        self.llm._replies.extend(replies)


def login(client, email, password):
    response = client.post(
        "/api/auth/login", json={"email": email, "password": password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def user_id(api, admin, email="analyst@example.com"):
    users = {u["email"]: u["id"] for u in api.get("/api/users", headers=admin).json()}
    return users[email]
