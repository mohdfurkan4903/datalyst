from datalyst.agent.prompts import (
    about_source,
    join_sections,
    render_context,
    render_schema,
)
from datalyst.agent.state import AgentState
from datalyst.catalog import Candidates, SchemaRetriever
from datalyst.core.models import DataSchema


def show_tables(
    retriever: SchemaRetriever,
    catalog: DataSchema,
    tables: list[str],
    candidates: Candidates,
) -> AgentState:
    """What the model is shown: these tables, those that join them, and what is known
    about the words of the question."""
    schema = retriever.assemble(catalog, tables)
    return {
        "schema": join_sections(
            about_source(catalog.description), render_schema(schema)
        ),
        "context": render_context(
            candidates.glossary, candidates.value_hints, candidates.examples
        ),
        "tables": [table.qualified_name for table in schema.tables],
    }
