from langchain_core.embeddings import Embeddings
from openai import APITimeoutError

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


