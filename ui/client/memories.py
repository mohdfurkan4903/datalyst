from ui.client.server import Server


class Memories:
    def __init__(self, server: Server) -> None:
        self._server = server

    def all(self) -> list[dict]:
        return self._server.get("/api/memories")

    def add(self, text: str, source_id: int | None = None) -> dict:
        return self._server.post(
            "/api/memories", json={"text": text, "source_id": source_id}
        )

    def delete(self, memory_id: int) -> None:
        self._server.delete(f"/api/memories/{memory_id}")

    def clear(self) -> None:
        self._server.delete("/api/memories")
