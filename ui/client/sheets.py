from ui.client.server import Server


class Sheets:
    def __init__(self, server: Server) -> None:
        self._server = server

    def create(
        self,
        name: str,
        links: list[str],
        key: str | None,
        policy: str,
        open_to_all: bool,
    ) -> dict:
        return self._server.post(
            "/api/sources/google-sheets",
            json={
                "name": name,
                "links": links,
                "service_account_key": key,
                "llm_data_policy": policy,
                "open_to_all": open_to_all,
            },
        )

    def about(self, source_id: int) -> dict:
        return self._server.get(f"/api/sources/{source_id}/google-sheets")

    def change(self, source_id: int, links: list[str], key: str | None) -> dict:
        """``key``: None keeps the stored one, and "" removes it."""
        return self._server.put(
            f"/api/sources/{source_id}/google-sheets",
            json={"links": links, "service_account_key": key},
        )

    def refresh(self, source_id: int) -> dict:
        return self._server.post(f"/api/sources/{source_id}/google-sheets/refresh")
