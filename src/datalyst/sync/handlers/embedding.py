import logging
from collections.abc import Iterator, Sequence
from datetime import timedelta
from itertools import batched

from datalyst.core.models import Job, JobRequest
from datalyst.enrichment.embeddings import (
    QUERY,
    EmbeddingDocument,
    build_documents,
    vector_literal,
)
from datalyst.metastore import Metastore
from datalyst.sync.job_requests import embed_source_request
from datalyst.sync.setup import JobContext

EMBED_BATCH_SIZE = 32
EMBED_CONTINUE_AFTER = timedelta(seconds=65)

logger = logging.getLogger(__package__)


def embed_source(job: Job, context: JobContext) -> list[JobRequest]:
    """Keeps the vectors that search uses up to date with the texts they are for."""
    if context.embeddings is None or not context.embedding_model:
        return []
    model = context.embedding_model
    vector_store = context.metastore.embeddings
    documents = _documents_of(job.source_id, context.metastore, context.embed_columns)
    pending = _without_unchanged(documents, vector_store.hashes(job.source_id, model))
    saved = 0
    for batch in batched(pending, EMBED_BATCH_SIZE):
        texts = [document.text for document in batch]
        try:
            vectors = context.embeddings.embed_documents(texts)
        except Exception:
            if not saved:
                raise
            logger.warning(
                "Embedding paused after %d of %d documents; continuing later",
                saved,
                len(pending),
                exc_info=True,
            )
            return [embed_source_request(job.source_id, EMBED_CONTINUE_AFTER)]
        saved += vector_store.save(job.source_id, model, _rows(batch, vectors))
    vector_store.keep_only(
        job.source_id, model, [_key(document) for document in documents]
    )
    return []


def _documents_of(
    source_id: int, metastore: Metastore, include_columns: bool
) -> list[EmbeddingDocument]:
    documents = build_documents(
        metastore.catalog.load_schema(source_id),
        metastore.catalog.object_ids(source_id),
        include_columns,
    )
    examples = [
        EmbeddingDocument(QUERY, example.id, example.question)
        for example in metastore.knowledge.examples(source_id)
        if example.id is not None
    ]
    return [*documents, *examples]


def _without_unchanged(
    documents: Sequence[EmbeddingDocument], saved_hashes: dict[tuple[str, int], str]
) -> list[EmbeddingDocument]:
    return [
        document
        for document in documents
        if saved_hashes.get(_key(document)) != document.content_hash
    ]


def _rows(
    documents: Sequence[EmbeddingDocument], vectors: Sequence[list[float]]
) -> Iterator[tuple[str, int, str, str]]:
    for document, vector in zip(documents, vectors, strict=True):
        yield (*_key(document), document.content_hash, vector_literal(vector))


def _key(document: EmbeddingDocument) -> tuple[str, int]:
    return document.object_type, document.object_id
