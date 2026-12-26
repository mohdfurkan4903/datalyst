from typing import Any

from ui.client.server import Server


class Activity:
    def __init__(self, server: Server) -> None:
        self._server = server

    def traces(self, **params: Any) -> list[dict]:
        return self._server.get("/api/traces", params=_filled_in(params))

    def trace(self, trace_id: str) -> dict:
        return self._server.get(f"/api/traces/{trace_id}")

    def logs(self, **params: Any) -> list[dict]:
        return self._server.get("/api/logs", params=_filled_in(params))

    def changes(self, **params: Any) -> list[dict]:
        return self._server.get("/api/audit", params=_filled_in(params))

    def usage(self) -> list[dict]:
        return self._server.get("/api/usage")


def _filled_in(params: dict[str, Any]) -> dict[str, Any]:
    return {name: value for name, value in params.items() if value not in (None, "")}
