from typing import Any

from ui.client.server import Server


class Questions:
    def __init__(self, server: Server) -> None:
        self._server = server

    def ask(
        self, source_id: int, question: str, conversation_id: int | None = None
    ) -> dict:
        return self._server.post(
            f"/api/sources/{source_id}/ask",
            json={"question": question, "conversation_id": conversation_id},
        )

    def ask_anywhere(self, question: str, conversation_id: int | None = None) -> dict:
        """Ask without a source: an ``answer``, or a ``suggestion`` of sources."""
        return self._server.post(
            "/api/ask",
            json={"question": question, "conversation_id": conversation_id},
        )

    def transcribe(self, source_id: int | None, audio: bytes) -> str:
        """What was said in a recording (WAV)."""
        at = "" if source_id is None else f"/sources/{source_id}"
        return self._server.post(
            f"/api{at}/transcribe",
            files={"audio": ("question.wav", audio, "audio/wav")},
        )["text"]

    def read_aloud(self, text: str, speaker: str | None = None) -> bytes:
        """The text as sound (WAV), read by the speaker in use or by another one."""
        return self._server.post_for_bytes(
            "/api/read-aloud", json={"text": text, "speaker": speaker}
        )

    def run_sql(self, source_id: int, sql: str) -> dict:
        return self._server.post(f"/api/sources/{source_id}/query", json={"sql": sql})

    def examples(self, source_id: int) -> list[dict]:
        return self._server.get(f"/api/sources/{source_id}/examples")

    def delete_example(self, source_id: int, example_id: int) -> None:
        self._server.delete(f"/api/sources/{source_id}/examples/{example_id}")

    def examples_anywhere(self, limit: int) -> list[dict]:
        return self._server.get("/api/examples", params={"limit": limit})

    def history(self, **params: Any) -> list[dict]:
        given = {name: value for name, value in params.items() if value is not None}
        return self._server.get("/api/history", params=given)

    def feedback(self, entry_id: int, value: int | None) -> None:
        self._server.post(
            f"/api/history/{entry_id}/feedback",
            json={"value": value},
        )

    def promote(self, entry_id: int) -> dict:
        return self._server.post(f"/api/history/{entry_id}/promote")
