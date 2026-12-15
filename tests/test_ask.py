import pytest

from psycopg import OperationalError
from ai_knowledge_assistant.embeddings import EmbeddingTimeoutError
import ai_knowledge_assistant.main as app_module
from ai_knowledge_assistant.answer_graph import build_answer_graph
from ai_knowledge_assistant.answering import AnswerDraft, ChatModelTimeoutError
from ai_knowledge_assistant.storage import SearchHit

def test_ask_returns_answer_and_citation(client, monkeypatch) -> None:
    question = "When are hotel receipts due?"
    hit = SearchHit(
        202, 2, "receipts-sample.pdf", 2,
        "Submit itemized hotel receipts within 14 days of checkout.", 0.8,
    )
    graph = build_answer_graph(
        lambda _query: [hit],
        lambda _question, _hits: AnswerDraft(
            status='answered',answer="Within 14 days of checkout.", cited_chunk_ids=[202]
        ),
        rewrite=str,
        min_score=0.35
    )

    def run_test_graph(text: str, *, request_id: str, **scope):
        assert text == question
        return graph.invoke({"question": text})

    monkeypatch.setattr(app_module, "run_answer_graph", run_test_graph)
    response = client.post("/ask", json={"question": f" {question} "})

    assert response.status_code == 200
    assert response.json() == {
        "status": "answered",
        "answer": "Within 14 days of checkout.",
        "citations": [{
            "chunk_id": 202,
            "document_id": 2,
            "filename": "receipts-sample.pdf",
            "page_number": 2,
        }],
    }

@pytest.mark.parametrize(
    ("scenario", "status_code", "message"),
    [
        ("embedding_timeout", 504, "Embedding request timed out"),
        ("generation_timeout", 504, "Answer generation timed out"),
        ("invalid_citation", 502, "Answer citation validation failed"),
        ("database_unavailable", 503, "Database is unavailable"),
        ("insufficient_evidence", 200, "I couldn't find enough evidence in the uploaded PDFs."),
    ],
)
def test_ask_reports_failure_or_insufficient_evidence(
    client, monkeypatch, scenario, status_code, message
) -> None:
    hit = SearchHit(
        202, 2, "receipts-sample.pdf", 2,
        "Submit receipts within 14 days of checkout.", 0.8,
    )

    def retrieve(_query: str) -> list[SearchHit]:
        if scenario == "embedding_timeout":
            raise EmbeddingTimeoutError("Embedding request timed out")

        if scenario == "database_unavailable":
            raise OperationalError("Injected database connection failure")

        if scenario == "insufficient_evidence":
            return []

        return [hit]

    def generate(_question: str, _hits: list[SearchHit]) -> AnswerDraft:
        if scenario == "generation_timeout":
            raise ChatModelTimeoutError("Answer generation timed out")
        return AnswerDraft(status='answered',answer="Within 14 days.", cited_chunk_ids=[999])
    
    def run_test_graph(question: str, *, request_id: str, **scope):
        graph = build_answer_graph(
            retrieve, generate, rewrite=str, min_score=0.35, request_id=request_id
        )
        return graph.invoke({"question": question})

    monkeypatch.setattr(app_module, "run_answer_graph", run_test_graph)
    response = client.post("/ask", json={"question": "When are receipts due?"})

    assert response.status_code == status_code
    assert response.headers["x-request-id"]
    if scenario == "insufficient_evidence":
        assert response.json() == {
            "status": "insufficient_evidence",
            "answer": message,
            "citations": [],
        }
    else:
        assert response.json() == {"detail": message}


@pytest.mark.parametrize("scope", [
    {"document_ids": []},
    {"document_ids": [False]},
    {"document_ids": [0]},
    {"document_ids": [2**63]},
    {"document_ids": [1, 2], "document_revisions": {"1": "a"}},
    {"document_revisions": {"1": "a"}},
])
def test_ask_rejects_malformed_scope(client, scope):
    response = client.post("/ask", json={"question": "What is covered?", **scope})
    assert response.status_code == 422
