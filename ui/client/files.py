from ui.client.server import Server


class Files:
    def __init__(self, server: Server) -> None:
        self._server = server

    def upload_as_source(
        self,
        name: str,
        filename: str,
        content: bytes,
        llm_data_policy: str,
        open_to_all: bool,
    ) -> dict:
        return self._server.post(
            "/api/sources/upload",
            data={
                "name": name,
                "llm_data_policy": llm_data_policy,
                "open_to_all": open_to_all,
            },
            files={"file": (filename, content)},
        )

    def attach(self, files: list[tuple[str, bytes]]) -> dict:
        """Files attached in a chat; they go to the user's personal source."""
        return self._server.post(
            "/api/sources/personal/files",
            files=[("files", (name, content)) for name, content in files],
        )

    def all(self, source_id: int) -> list[dict]:
        return self._server.get(f"/api/sources/{source_id}/files")

    def add(self, source_id: int, filename: str, content: bytes) -> list[dict]:
        return self._server.post(
            f"/api/sources/{source_id}/files",
            files={"file": (filename, content)},
        )

    def delete(self, source_id: int, table: str) -> None:
        self._server.delete(f"/api/sources/{source_id}/files/{table}")

    def database(self, source_id: int) -> dict:
        return self._server.get(f"/api/sources/{source_id}/database")

    def replace_database(self, source_id: int, filename: str, content: bytes) -> dict:
        return self._server.put(
            f"/api/sources/{source_id}/database",
            files={"file": (filename, content)},
        )
