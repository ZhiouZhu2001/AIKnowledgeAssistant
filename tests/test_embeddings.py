import httpx2
import pytest

from openai import APITimeoutError
from langchain_core.embeddings import Embeddings

from ai_knowledge_assistant.embeddings import (
    embed_pdf_chunks,
    EmbeddingTimeoutError
    )


class FakeEmbeddings(Embeddings):
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        assert texts == ["Hotel allowance", "Breakfast is included"]
        return [[1.0, 0.0], [0.0, 1.0]]


    def embed_query(self, text: str) -> list[float]:
        raise AssertionError("Unexpected query embedding")
    
class TimeoutEmbeddings(FakeEmbeddings):
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        request = httpx2.Request("POST",
        "https://api.openai.com/v1/embeddings")
        raise APITimeoutError(request=request)

def test_embed_pdf_chunks_keeps_pages_and_vectors_aligned() -> None:
    chunks = [(1, "Hotel allowance"), (3, "Breakfast is included")]
    
    assert embed_pdf_chunks(chunks, FakeEmbeddings()) == [
        (1, "Hotel allowance", [1.0 , 0.0]),
        (3, "Breakfast is included", [0.0 , 1.0]),
    ]



def test_embed_pdf_chunks_reports_provider_timeout() -> None:
    with pytest.raises(EmbeddingTimeoutError, match="Embedding request timed out"):
        embed_pdf_chunks([(1, "Hotel allowance")], TimeoutEmbeddings())