from ui.client.server import Server

MOST_AT_ONCE = 200  # the API gives no more


class Chats:
    def __init__(self, server: Server) -> None:
        self._server = server

    def all(self, limit: int = 50) -> list[dict]:
        """The user's own chats about every source, the latest first."""
        chats: list[dict] = []
        while len(chats) < limit:
            size = min(limit - len(chats), MOST_AT_ONCE)
            part = {"limit": size, "offset": len(chats)}
            found = self._server.get("/api/conversations", params=part)
            chats += found
            if len(found) < size:
                break
        return chats

    def open(self, conversation_id: int) -> dict:
        return self._server.get(f"/api/conversations/{conversation_id}")

    def rename(self, conversation_id: int, title: str) -> None:
        self._server.put(f"/api/conversations/{conversation_id}", json={"title": title})

    def delete(self, conversation_id: int) -> None:
        self._server.delete(f"/api/conversations/{conversation_id}")
