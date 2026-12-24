from typing import Any

from ui.client.server import Server


class S3:
    def __init__(self, server: Server) -> None:
        self._server = server

    def create(self, **fields: Any) -> dict:
        return self._server.post("/api/sources/s3", json=fields)

    def about(self, source_id: int) -> dict:
        return self._server.get(f"/api/sources/{source_id}/s3")

    def change(self, source_id: int, **fields: Any) -> dict:
        """Without ``secret_key`` (None), the stored one is kept."""
        return self._server.put(f"/api/sources/{source_id}/s3", json=fields)

    def pdf(self, source_id: int, key: str) -> bytes:
        path = f"/api/sources/{source_id}/s3/pdf"
        return self._server.get_bytes(path, params={"key": key})

    def add_pdf(
        self, source_id: int, key: str, version: str, filename: str, content: bytes
    ) -> dict:
        return self._server.post(
            f"/api/sources/{source_id}/s3/pdf",
            data={"key": key, "version": version},
            files={"file": (filename, content)},
        )
