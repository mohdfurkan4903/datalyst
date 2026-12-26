from ui.client.server import Server


class Account:
    def __init__(self, server: Server) -> None:
        self._server = server

    def use_token(self, token: str | None) -> None:
        """Continues an earlier sign-in; None ends it."""
        self._server.token = token

    def login(self, email: str, password: str) -> dict:
        data = self._server.post(
            "/api/auth/login", json={"email": email, "password": password}
        )
        self._server.token = data["access_token"]
        return data

    def logout(self) -> None:
        self._server.post("/api/auth/logout")

    def set_up(self, email: str, password: str, name: str) -> dict:
        data = self._server.post(
            "/api/auth/setup",
            json={"email": email, "password": password, "name": name},
        )
        self._server.token = data["access_token"]
        return data

    def setup_status(self) -> dict:
        return self._server.get("/api/auth/setup")

    def me(self) -> dict:
        return self._server.get("/api/auth/me")

    def change_password(self, current: str, new: str) -> None:
        self._server.post(
            "/api/auth/password",
            json={"current_password": current, "new_password": new},
        )
