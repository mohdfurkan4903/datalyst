from typing import Any

from ui.client.server import Server


class Settings:
    def __init__(self, server: Server) -> None:
        self._server = server

    def all(self) -> list[dict]:
        return self._server.get("/api/settings")

    def update(
        self, values: dict[str, Any], reset: list[str] | None = None
    ) -> list[dict]:
        return self._server.put(
            "/api/settings", json={"values": values, "reset": reset or []}
        )

    def export(self, file_format: str = "ini") -> str:
        return self._server.get_text(
            "/api/settings/export", params={"format": file_format}
        )

    def test(self, target: str) -> dict:
        return self._server.post("/api/settings/test", json={"target": target})
