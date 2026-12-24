from ui.client.server import Server


class AiTools:
    def __init__(self, server: Server) -> None:
        self._server = server

    def tokens(self, everyone: bool = False) -> list[dict]:
        params = {"everyone": "true"} if everyone else {}
        return self._server.get("/api/tokens", params=params)

    def create_token(self, name: str, days: int) -> dict:
        return self._server.post("/api/tokens", json={"name": name, "days": days})

    def delete_token(self, token_id: int) -> None:
        self._server.delete(f"/api/tokens/{token_id}")

    def connections(self, everyone: bool = False) -> list[dict]:
        params = {"everyone": "true"} if everyone else {}
        return self._server.get("/api/connections", params=params)

    def disconnect(self, connection_id: int) -> None:
        self._server.delete(f"/api/connections/{connection_id}")
