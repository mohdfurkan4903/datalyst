from typing import Any
from urllib.parse import quote

import httpx

DEFAULT_TIMEOUT = httpx.Timeout(10.0, read=300.0)
# A small server needs some seconds for every scanned page.
SCANS_TIMEOUT = httpx.Timeout(10.0, read=900.0)


class ApiError(Exception):
    def __init__(
        self, status: int, message: str, conversation_id: int | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.conversation_id = conversation_id  # the chat a failed question is in

    @property
    def unauthorized(self) -> bool:
        return self.status == 401


class DatalystClient:
    def __init__(
        self,
        base_url: str,
        token: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=DEFAULT_TIMEOUT,
            # Only for connections that could not be made, so nothing is sent twice:
            # a restart of the server passes unnoticed.
            transport=transport or httpx.HTTPTransport(retries=3),
        )
        self.token = token

    def login(self, email: str, password: str) -> dict:
        data = self._call(
            "POST", "/api/auth/login", json={"email": email, "password": password}
        )
        self.token = data["access_token"]
        return data

    def setup_status(self) -> dict:
        return self._call("GET", "/api/auth/setup")

    def set_up(self, email: str, password: str, name: str) -> dict:
        data = self._call(
            "POST",
            "/api/auth/setup",
            json={"email": email, "password": password, "name": name},
        )
        self.token = data["access_token"]
        return data

    def me(self) -> dict:
        return self._call("GET", "/api/auth/me")

    def change_password(self, current: str, new: str) -> None:
        self._call(
            "POST",
            "/api/auth/password",
            json={"current_password": current, "new_password": new},
        )

    def usage(self) -> list[dict]:
        return self._call("GET", "/api/usage")

    def sources(self) -> list[dict]:
        return self._call("GET", "/api/sources")

    def create_source(self, **fields: Any) -> dict:
        return self._call("POST", "/api/sources", json=fields)

    def upload_source(
        self, name: str, filename: str, content: bytes, llm_data_policy: str
    ) -> dict:
        return self._call(
            "POST",
            "/api/sources/upload",
            data={"name": name, "llm_data_policy": llm_data_policy},
            files={"file": (filename, content)},
        )

    def attach_files(self, files: list[tuple[str, bytes]]) -> dict:
        """Files attached in a chat; they go to the user's personal source."""
        return self._call(
            "POST",
            "/api/sources/personal/files",
            files=[("files", (name, content)) for name, content in files],
        )

    def pdf_tables(
        self, filename: str, content: bytes, password: str, pages: str, policy: str
    ) -> dict:
        """The tables in a PDF, to be checked. Nothing is stored."""
        return self._call(
            "POST",
            "/api/pdf/tables",
            data={
                "password": password,
                "pages": pages,
                "llm_data_policy": policy,
            },
            files={"file": (filename, content)},
            timeout=SCANS_TIMEOUT,
        )

    def pdf_page(
        self, filename: str, content: bytes, password: str, page: int
    ) -> bytes:
        return self._call(
            "POST",
            "/api/pdf/page",
            raw=True,
            data={"password": password, "page": str(page)},
            files={"file": (filename, content)},
        )

    def source_files(self, source_id: int) -> list[dict]:
        return self._call("GET", f"/api/sources/{source_id}/files")

    def add_source_file(
        self, source_id: int, filename: str, content: bytes
    ) -> list[dict]:
        return self._call(
            "POST",
            f"/api/sources/{source_id}/files",
            files={"file": (filename, content)},
        )

    def delete_source_file(self, source_id: int, table: str) -> None:
        self._call("DELETE", f"/api/sources/{source_id}/files/{table}")

    def source_database(self, source_id: int) -> dict:
        return self._call("GET", f"/api/sources/{source_id}/database")

    def replace_database(self, source_id: int, filename: str, content: bytes) -> dict:
        return self._call(
            "PUT",
            f"/api/sources/{source_id}/database",
            files={"file": (filename, content)},
        )

    def create_sheets(
        self, name: str, links: list[str], key: str | None, policy: str
    ) -> dict:
        return self._call(
            "POST",
            "/api/sources/google-sheets",
            json={
                "name": name,
                "links": links,
                "service_account_key": key,
                "llm_data_policy": policy,
            },
        )

    def source_sheets(self, source_id: int) -> dict:
        return self._call("GET", f"/api/sources/{source_id}/google-sheets")

    def change_sheets(self, source_id: int, links: list[str], key: str | None) -> dict:
        """``key``: None keeps the stored one, and "" removes it."""
        return self._call(
            "PUT",
            f"/api/sources/{source_id}/google-sheets",
            json={"links": links, "service_account_key": key},
        )

    def refresh_sheets(self, source_id: int) -> dict:
        return self._call("POST", f"/api/sources/{source_id}/google-sheets/refresh")

    def create_s3(self, **fields: Any) -> dict:
        return self._call("POST", "/api/sources/s3", json=fields)

    def source_s3(self, source_id: int) -> dict:
        return self._call("GET", f"/api/sources/{source_id}/s3")

    def change_s3(self, source_id: int, **fields: Any) -> dict:
        """Without ``secret_key`` (None), the stored one is kept."""
        return self._call("PUT", f"/api/sources/{source_id}/s3", json=fields)

    def s3_pdf(self, source_id: int, key: str) -> bytes:
        path = f"/api/sources/{source_id}/s3/pdf"
        return self._call("GET", path, raw=True, params={"key": key})

    def add_s3_pdf(
        self, source_id: int, key: str, version: str, filename: str, content: bytes
    ) -> dict:
        return self._call(
            "POST",
            f"/api/sources/{source_id}/s3/pdf",
            data={"key": key, "version": version},
            files={"file": (filename, content)},
        )

    def update_source(self, source_id: int, **fields: Any) -> dict:
        return self._call("PATCH", f"/api/sources/{source_id}", json=fields)

    def source_connection(self, source_id: int) -> dict:
        return self._call("GET", f"/api/sources/{source_id}/connection")

    def test_connection(self, connection: dict, source_id: int | None = None) -> dict:
        return self._call(
            "POST",
            "/api/sources/test-connection",
            json={"connection": connection, "source_id": source_id},
        )

    def delete_source(self, source_id: int) -> None:
        self._call("DELETE", f"/api/sources/{source_id}")

    def sync_source(self, source_id: int) -> dict:
        return self._call("POST", f"/api/sources/{source_id}/sync")

    def source_status(self, source_id: int) -> dict:
        return self._call("GET", f"/api/sources/{source_id}/status")

    def source_access(self, source_id: int) -> dict:
        return self._call("GET", f"/api/sources/{source_id}/access")

    def set_source_access(
        self, source_id: int, open_to_all: bool, user_ids: list[int]
    ) -> dict:
        return self._call(
            "PUT",
            f"/api/sources/{source_id}/access",
            json={"open_to_all": open_to_all, "user_ids": user_ids},
        )

    def ask(
        self, source_id: int, question: str, conversation_id: int | None = None
    ) -> dict:
        return self._call(
            "POST",
            f"/api/sources/{source_id}/ask",
            json={"question": question, "conversation_id": conversation_id},
        )

    def ask_anywhere(self, question: str, conversation_id: int | None = None) -> dict:
        """Ask without a source: an ``answer``, or a ``suggestion`` of sources."""
        return self._call(
            "POST",
            "/api/ask",
            json={"question": question, "conversation_id": conversation_id},
        )

    def transcribe(self, source_id: int | None, audio: bytes) -> str:
        """What was said in a recording (WAV)."""
        at = "" if source_id is None else f"/sources/{source_id}"
        return self._call(
            "POST",
            f"/api{at}/transcribe",
            files={"audio": ("question.wav", audio, "audio/wav")},
        )["text"]

    def conversations(self, limit: int = 50) -> list[dict]:
        """The user's own chats about every source, the latest first."""
        return self._call("GET", "/api/conversations", params={"limit": limit})

    def conversation(self, conversation_id: int) -> dict:
        return self._call("GET", f"/api/conversations/{conversation_id}")

    def rename_conversation(self, conversation_id: int, title: str) -> None:
        self._call(
            "PUT", f"/api/conversations/{conversation_id}", json={"title": title}
        )

    def delete_conversation(self, conversation_id: int) -> None:
        self._call("DELETE", f"/api/conversations/{conversation_id}")

    def memories(self) -> list[dict]:
        return self._call("GET", "/api/memories")

    def add_memory(self, text: str, source_id: int | None = None) -> dict:
        return self._call(
            "POST", "/api/memories", json={"text": text, "source_id": source_id}
        )

    def delete_memory(self, memory_id: int) -> None:
        self._call("DELETE", f"/api/memories/{memory_id}")

    def clear_memories(self) -> None:
        self._call("DELETE", "/api/memories")

    def run_sql(self, source_id: int, sql: str) -> dict:
        return self._call("POST", f"/api/sources/{source_id}/query", json={"sql": sql})

    def examples(self, source_id: int) -> list[dict]:
        return self._call("GET", f"/api/sources/{source_id}/examples")

    def examples_anywhere(self, limit: int) -> list[dict]:
        return self._call("GET", "/api/examples", params={"limit": limit})

    def tables(self, source_id: int) -> list[dict]:
        return self._call("GET", f"/api/sources/{source_id}/tables")

    def table(self, source_id: int, table: str) -> dict:
        return self._call("GET", f"/api/sources/{source_id}/tables/{_part(table)}")

    def describe(
        self, source_id: int, table: str, column: str | None, text: str | None
    ) -> None:
        """Describe a table, or one of its columns. None: the automatic text again."""
        path = f"/api/sources/{source_id}/tables/{_part(table)}"
        if column is not None:
            path += f"/columns/{_part(column)}"
        self._call("PUT", f"{path}/description", json={"description": text})

    def relationships(self, source_id: int) -> list[dict]:
        return self._call("GET", f"/api/sources/{source_id}/relationships")

    def add_relationship(self, source_id: int, child: str, parent: str) -> dict:
        return self._call(
            "POST",
            f"/api/sources/{source_id}/relationships",
            json={"child": child, "parent": parent},
        )

    def set_relationship(self, source_id: int, link_id: int, status: str) -> None:
        self._call(
            "PATCH",
            f"/api/sources/{source_id}/relationships/{link_id}",
            json={"status": status},
        )

    def terms(self, source_id: int) -> list[dict]:
        return self._call("GET", f"/api/sources/{source_id}/glossary")

    def save_term(
        self, source_id: int, term: str, definition: str, sql_hint: str | None
    ) -> dict:
        return self._call(
            "PUT",
            f"/api/sources/{source_id}/glossary/{_part(term)}",
            json={"definition": definition, "sql_hint": sql_hint},
        )

    def delete_term(self, source_id: int, term: str) -> None:
        self._call("DELETE", f"/api/sources/{source_id}/glossary/{_part(term)}")

    def history(self, **params: Any) -> list[dict]:
        clean = {k: v for k, v in params.items() if v is not None}
        return self._call("GET", "/api/history", params=clean)

    def tokens(self, everyone: bool = False) -> list[dict]:
        params = {"everyone": "true"} if everyone else {}
        return self._call("GET", "/api/tokens", params=params)

    def create_token(self, name: str, days: int) -> dict:
        return self._call("POST", "/api/tokens", json={"name": name, "days": days})

    def delete_token(self, token_id: int) -> None:
        self._call("DELETE", f"/api/tokens/{token_id}")

    def connections(self, everyone: bool = False) -> list[dict]:
        params = {"everyone": "true"} if everyone else {}
        return self._call("GET", "/api/connections", params=params)

    def disconnect(self, connection_id: int) -> None:
        self._call("DELETE", f"/api/connections/{connection_id}")

    def traces(self, **params: Any) -> list[dict]:
        clean = {k: v for k, v in params.items() if v not in (None, "")}
        return self._call("GET", "/api/traces", params=clean)

    def trace(self, trace_id: str) -> dict:
        return self._call("GET", f"/api/traces/{trace_id}")

    def logs(self, **params: Any) -> list[dict]:
        clean = {k: v for k, v in params.items() if v not in (None, "")}
        return self._call("GET", "/api/logs", params=clean)

    def feedback(
        self, entry_id: int, value: int | None, note: str | None = None
    ) -> None:
        self._call(
            "POST",
            f"/api/history/{entry_id}/feedback",
            json={"value": value, "note": note},
        )

    def promote(self, entry_id: int) -> dict:
        return self._call("POST", f"/api/history/{entry_id}/promote")

    def users(self) -> list[dict]:
        return self._call("GET", "/api/users")

    def create_user(self, **fields: Any) -> dict:
        return self._call("POST", "/api/users", json=fields)

    def update_user(self, user_id: int, **fields: Any) -> dict:
        return self._call("PATCH", f"/api/users/{user_id}", json=fields)

    def delete_user(self, user_id: int) -> None:
        self._call("DELETE", f"/api/users/{user_id}")

    def settings(self) -> list[dict]:
        return self._call("GET", "/api/settings")

    def update_settings(
        self, values: dict[str, Any], reset: list[str] | None = None
    ) -> list[dict]:
        return self._call(
            "PUT", "/api/settings", json={"values": values, "reset": reset or []}
        )

    def export_settings(self, fmt: str = "ini") -> str:
        return self._call(
            "GET", "/api/settings/export", params={"format": fmt}, text=True
        )

    def test_settings(self, target: str) -> dict:
        return self._call("POST", "/api/settings/test", json={"target": target})

    def _call(
        self,
        method: str,
        path: str,
        text: bool = False,
        raw: bool = False,
        **kwargs: Any,
    ) -> Any:
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        try:
            response = self._http.request(method, path, headers=headers, **kwargs)
        except httpx.TimeoutException as e:
            raise ApiError(0, "The server took too long to answer. Try again.") from e
        except httpx.HTTPError as e:
            raise ApiError(
                0, "Cannot reach the Datalyst server. Try again in a moment."
            ) from e
        if response.status_code >= 400:
            raise _error(response)
        if text:
            return response.text
        if raw:
            return response.content
        if response.status_code == 204 or not response.content:
            return None
        try:
            return response.json()
        except ValueError as e:  # a proxy's page, not Datalyst's answer
            raise ApiError(0, FALLBACK_MESSAGE) from e


def _part(name: str) -> str:
    """A name as one part of an address, whatever characters it has."""
    return quote(name, safe="")


FALLBACK_MESSAGE = "The server could not complete the request. Try again."


def _error(response: httpx.Response) -> ApiError:
    """The server's short explanation; never raw bodies such as proxy error pages."""
    try:
        body = response.json()
    except ValueError:
        body = None
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict) and isinstance(error.get("message"), str):
        chat = error.get("conversation_id")
        return ApiError(response.status_code, error["message"], chat)
    return ApiError(response.status_code, FALLBACK_MESSAGE)
