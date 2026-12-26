from typing import Any

from ui.client.server import Server


class Sources:
    def __init__(self, server: Server) -> None:
        self._server = server

    def all(self) -> list[dict]:
        return self._server.get("/api/sources")

    def create(self, **fields: Any) -> dict:
        return self._server.post("/api/sources", json=fields)

    def update(self, source_id: int, **fields: Any) -> dict:
        return self._server.patch(f"/api/sources/{source_id}", json=fields)

    def delete(self, source_id: int) -> None:
        self._server.delete(f"/api/sources/{source_id}")

    def sync(self, source_id: int) -> dict:
        return self._server.post(f"/api/sources/{source_id}/sync")

    def status(self, source_id: int) -> dict:
        return self._server.get(f"/api/sources/{source_id}/status")

    def connection(self, source_id: int) -> dict:
        return self._server.get(f"/api/sources/{source_id}/connection")

    def test_connection(self, connection: dict, source_id: int | None = None) -> dict:
        return self._server.post(
            "/api/sources/test-connection",
            json={"connection": connection, "source_id": source_id},
        )

    def access(self, source_id: int) -> dict:
        return self._server.get(f"/api/sources/{source_id}/access")

    def set_access(
        self,
        source_id: int,
        open_to_all: bool,
        user_ids: list[int],
        group_ids: list[int],
        seen: dict,
    ) -> dict:
        """``seen`` is the access these were chosen from: what others changed since
        then stays."""
        return self._server.put(
            f"/api/sources/{source_id}/access",
            json={
                "open_to_all": open_to_all,
                "user_ids": user_ids,
                "group_ids": group_ids,
                "known_user_ids": seen["user_ids"],
                "known_group_ids": seen["group_ids"],
            },
        )
