from typing import Any

from ui.client.server import Server


class Groups:
    def __init__(self, server: Server) -> None:
        self._server = server

    def all(self) -> list[dict]:
        return self._server.get("/api/groups")

    def create(self, name: str, user_ids: list[int]) -> dict:
        return self._server.post(
            "/api/groups", json={"name": name, "user_ids": user_ids}
        )

    def update(self, group_id: int, **fields: Any) -> dict:
        return self._server.patch(f"/api/groups/{group_id}", json=fields)

    def delete(self, group_id: int) -> None:
        self._server.delete(f"/api/groups/{group_id}")
