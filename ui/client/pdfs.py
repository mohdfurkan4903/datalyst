import httpx

from ui.client.server import Server

# A small server needs some seconds for every scanned page.
SCANS_TIMEOUT = httpx.Timeout(10.0, read=900.0)


class Pdfs:
    def __init__(self, server: Server) -> None:
        self._server = server

    def tables(
        self, filename: str, content: bytes, password: str, pages: str, policy: str
    ) -> dict:
        """The tables in a PDF, to be checked. Nothing is stored."""
        return self._server.post(
            "/api/pdf/tables",
            data={
                "password": password,
                "pages": pages,
                "llm_data_policy": policy,
            },
            files={"file": (filename, content)},
            timeout=SCANS_TIMEOUT,
        )

    def page(self, filename: str, content: bytes, password: str, page: int) -> bytes:
        return self._server.post_for_bytes(
            "/api/pdf/page",
            data={"password": password, "page": str(page)},
            files={"file": (filename, content)},
        )
