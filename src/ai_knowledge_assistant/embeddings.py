from langchain_core.embeddings import Embeddings
from langchain_openai import OpenAIEmbeddings
from openai import APITimeoutError

EMBEDDING_MODEL = "text-embedding-3-small"


class EmbeddingTimeoutError(TimeoutError):
    """The embedding provider did not respond in time."""

def embed_pdf_chunks(
    chunks: list[tuple[int, str]], embedder: Embeddings
) -> list[tuple[int, str, list[float]]]:
    texts = [text for _, text in chunks]
    try:
        vectors = embedder.embed_documents(texts)
    except APITimeoutError as exc:
        raise EmbeddingTimeoutError("Embedding request timed out") from exc

    return [
        (page_number, text, vector)
        for (page_number, text), vector in zip(chunks, vectors, strict=True)
    ]

def create_embedder() -> Embeddings:
    return OpenAIEmbeddings(
        model=EMBEDDING_MODEL,
        request_timeout=15,
        max_retries=0,
    )

def embed_question(question: str, embedder: Embeddings) -> list[float]:
    try:
        return embedder.embed_query(question)
    except APITimeoutError as exc:
        raise EmbeddingTimeoutError("Embedding request timed out") from exc
