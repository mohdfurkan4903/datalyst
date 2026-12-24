from ui.client.server import Server, as_path_part


class Catalog:
    def __init__(self, server: Server) -> None:
        self._server = server

    def tables(self, source_id: int) -> list[dict]:
        return self._server.get(f"/api/sources/{source_id}/tables")

    def table(self, source_id: int, table: str) -> dict:
        return self._server.get(
            f"/api/sources/{source_id}/tables/{as_path_part(table)}"
        )

    def describe(
        self, source_id: int, table: str, column: str | None, text: str | None
    ) -> None:
        """Describe a table, or one of its columns. None: the automatic text again."""
        path = f"/api/sources/{source_id}/tables/{as_path_part(table)}"
        if column is not None:
            path += f"/columns/{as_path_part(column)}"
        self._server.put(f"{path}/description", json={"description": text})

    def relationships(self, source_id: int) -> list[dict]:
        return self._server.get(f"/api/sources/{source_id}/relationships")

    def add_relationship(self, source_id: int, child: str, parent: str) -> dict:
        return self._server.post(
            f"/api/sources/{source_id}/relationships",
            json={"child": child, "parent": parent},
        )

    def set_relationship(self, source_id: int, link_id: int, status: str) -> None:
        self._server.patch(
            f"/api/sources/{source_id}/relationships/{link_id}",
            json={"status": status},
        )

    def terms(self, source_id: int) -> list[dict]:
        return self._server.get(f"/api/sources/{source_id}/glossary")

    def save_term(
        self, source_id: int, term: str, definition: str, sql_hint: str | None
    ) -> dict:
        return self._server.put(
            f"/api/sources/{source_id}/glossary/{as_path_part(term)}",
            json={"definition": definition, "sql_hint": sql_hint},
        )

    def delete_term(self, source_id: int, term: str) -> None:
        self._server.delete(f"/api/sources/{source_id}/glossary/{as_path_part(term)}")
