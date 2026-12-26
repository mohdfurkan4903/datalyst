"""Reads what the model made of an admin's words. It may be wrong: only names that
exist are suggested, and what was said about others is given back, not dropped."""

from collections.abc import Iterator, Sequence

from pydantic import BaseModel, Field, ValidationError

from datalyst.core.models import (
    DataSchema,
    GlossaryTerm,
    SuggestedDescription,
    SuggestedLink,
    SuggestedTerm,
    Suggestions,
)
from datalyst.core.names import visible
from datalyst.enrichment.json_reply import read_json_object
from datalyst.enrichment.short_text import shorten
from datalyst.services.describing.known_names import KnownNames, column_of

MAX_TEXT = 2000
MAX_TERM = 200


class _TableReply(BaseModel):
    description: str | None = None
    columns: dict[str, str | None] = Field(default_factory=dict)


class _LinkReply(BaseModel):
    child: str = Field(alias="from")
    parent: str = Field(alias="to")


class _Reply(BaseModel):
    source: str | None = None
    tables: dict[str, _TableReply] = Field(default_factory=dict)
    terms: dict[str, str | None] = Field(default_factory=dict)
    links: list[_LinkReply] = Field(default_factory=list)
    not_placed: list[str] = Field(default_factory=list)


def parse_suggestions(
    text: str, schema: DataSchema, glossary: Sequence[GlossaryTerm]
) -> Suggestions:
    """Raises ValueError, with a reason the model can act on, if it is unusable."""
    given = {k: v for k, v in read_json_object(text).items() if v is not None}
    try:
        reply = _Reply.model_validate(given)
    except ValidationError as e:
        first = e.errors()[0]
        where = ".".join(map(str, first["loc"]))
        raise ValueError(f"unexpected shape at {where}: {first['msg']}") from e
    return _Reader(schema, glossary).read(reply)


class _Reader:
    def __init__(self, schema: DataSchema, glossary: Sequence[GlossaryTerm]) -> None:
        self._schema = schema
        self._names = KnownNames(schema)
        self._terms = {term.term.casefold(): term for term in glossary}
        self._not_placed: list[str] = []

    def read(self, reply: _Reply) -> Suggestions:
        self._not_placed = [text for each in reply.not_placed if (text := _tidy(each))]
        descriptions = [
            each
            for each in self._descriptions(reply)
            if _is_new(each.text, each.current)
        ]
        terms = [
            each
            for each in self._suggested_terms(reply)
            if _is_new(each.definition, each.current)
        ]
        return Suggestions(
            descriptions=descriptions,
            terms=terms,
            links=self._links(reply),
            not_placed=list(dict.fromkeys(self._not_placed)),
        )

    def _descriptions(self, reply: _Reply) -> Iterator[SuggestedDescription]:
        if text := _tidy(reply.source):
            yield SuggestedDescription(text=text, current=self._schema.description)
        for written, about in reply.tables.items():
            table = self._names.table(written)
            if table is None:
                self._give_back(written, about.description)
                for column_name, meaning in about.columns.items():
                    self._give_back(f"{written}.{column_name}", meaning)
                continue
            name = table.qualified_name
            if text := _tidy(about.description):
                yield SuggestedDescription(
                    table=name, text=text, current=table.description
                )
            for column_name, meaning in about.columns.items():
                column = column_of(table, column_name)
                if column is None:
                    self._give_back(f"{name}.{column_name}", meaning)
                elif text := _tidy(meaning):
                    yield SuggestedDescription(
                        table=name,
                        column=column.name,
                        text=text,
                        current=column.description,
                    )

    def _suggested_terms(self, reply: _Reply) -> Iterator[SuggestedTerm]:
        for written, meaning in reply.terms.items():
            term, definition = _tidy(written), _tidy(meaning)
            if not definition:
                continue
            if len(term) > MAX_TERM or not any(letter.isalnum() for letter in term):
                self._not_placed.append(definition)
                continue
            saved = self._terms.get(term.casefold())
            yield SuggestedTerm(
                term=saved.term if saved else term,
                definition=definition,
                current=saved.definition if saved else None,
                sql_hint=saved.sql_hint if saved else None,
            )

    def _links(self, reply: _Reply) -> list[SuggestedLink]:
        known = {
            (f"{table.qualified_name}.{key.column}", _target(key))
            for table in self._schema.tables
            for key in table.foreign_keys
        }
        links = []
        for written in reply.links:
            child = self._names.column(written.child)
            parent = self._names.column(written.parent)
            if child is None or parent is None or child == parent:
                self._not_placed.append(f"{written.child} belongs to {written.parent}")
                continue
            ends = (child.qualified_name, parent.qualified_name)
            if ends not in known:
                known.add(ends)
                links.append(SuggestedLink(child=ends[0], parent=ends[1]))
        return links

    def _give_back(self, name: str, meaning: str | None) -> None:
        if text := _tidy(meaning):
            self._not_placed.append(f"{_tidy(name)}: {text}")


def _target(key) -> str:
    return f"{key.references_table}.{key.references_column}"


def _tidy(text: str | None) -> str:
    """On one line, and without characters that can't be saved."""
    kept = (text or "").replace("\x00", "").encode("utf-8", "ignore").decode()
    return shorten(" ".join(kept.split()), MAX_TEXT) if visible(kept) else ""


def _is_new(text: str, current: str | None) -> bool:
    return _compared(text) != _compared(current or "")


def _compared(text: str) -> str:
    """A full stop or a capital more is nothing to check."""
    return " ".join(text.split()).rstrip(".").casefold()
