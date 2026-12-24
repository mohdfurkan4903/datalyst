from ui.client.server import Server


class Chats:
    def __init__(self, server: Server) -> None:
        self._server = server

    def all(self, limit: int = 50) -> list[dict]:
        """The user's own chats about every source, the latest first."""
        return self._server.get("/api/conversations", params={"limit": limit})

    def open(self, conversation_id: int) -> dict:
        return self._server.get(f"/api/conversations/{conversation_id}")

    def rename(self, conversation_id: int, title: str) -> None:
        self._server.put(f"/api/conversations/{conversation_id}", json={"title": title})

    def delete(self, conversation_id: int) -> None:
        self._server.delete(f"/api/conversations/{conversation_id}")
