from typing import Any

from ui.client.server import Server


class Users:
    def __init__(self, server: Server) -> None:
        self._server = server

    def all(self) -> list[dict]:
        return self._server.get("/api/users")

    def create(self, **fields: Any) -> dict:
        return self._server.post("/api/users", json=fields)

    def update(self, user_id: int, **fields: Any) -> dict:
        return self._server.patch(f"/api/users/{user_id}", json=fields)

    def delete(self, user_id: int) -> None:
        self._server.delete(f"/api/users/{user_id}")
