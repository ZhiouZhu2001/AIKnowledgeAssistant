from langchain_core.embeddings import Embeddings
from psycopg import Connection

from .embeddings import embed_question, create_embedder
from .storage import SearchHit, StaleSelectionError, list_indexed_documents, search_chunks

class EmptyKnowledgeBaseError(RuntimeError):
    """There are no indexed PDF chunks to search."""

def retrieve_chunks(
    connection: Connection,
    question: str,
    embedder: Embeddings | None = None,
    *,
    top_k: int,
    document_ids: list[int] | None = None,
    document_revisions: dict[int, str] | None = None,
) -> list[SearchHit]:
    if document_ids is None:
        if connection.execute("SELECT 1 FROM document_chunks LIMIT 1").fetchone() is None:
            raise EmptyKnowledgeBaseError("Upload a PDF first")
    else:
        validate_selection(connection, document_ids, document_revisions)

    if embedder is None:
        embedder = create_embedder()

    query_embedding = embed_question(question, embedder)
    hits = search_chunks(connection, query_embedding, top_k=top_k, document_ids=document_ids)
    # Check for reindexing during the provider call without holding database locks.
    if document_ids is not None:
        validate_selection(connection, document_ids, document_revisions)
    return hits


def validate_selection(
    connection: Connection,
    document_ids: list[int],
    revisions: dict[int, str] | None,
) -> None:
    valid = {
        doc.document_id for doc in list_indexed_documents(connection, document_ids)
        if revisions is None or revisions.get(doc.document_id) == doc.revision
    }
    stale = set(document_ids) - valid
    if stale:
        raise StaleSelectionError(sorted(stale))
