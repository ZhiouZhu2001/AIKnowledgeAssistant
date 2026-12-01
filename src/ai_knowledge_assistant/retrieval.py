from langchain_core.embeddings import Embeddings
from psycopg import Connection

from .embeddings import embed_question, create_embedder
from .storage import SearchHit, search_chunks

class EmptyKnowledgeBaseError(RuntimeError):
    """There are no indexed PDF chunks to search."""

def retrieve_chunks(
    connection: Connection,
    question: str,
    embedder: Embeddings | None = None,
    *,
    top_k: int,
) -> list[SearchHit]:
    indexed_chunk = connection.execute(
        "SELECT 1 FROM document_chunks LIMIT 1"
    ).fetchone()
    if indexed_chunk is None:
        raise EmptyKnowledgeBaseError("Upload a PDF first")

    if embedder is None:
        embedder = create_embedder()

    query_embedding = embed_question(question, embedder)
    return search_chunks(connection, query_embedding, top_k=top_k)
