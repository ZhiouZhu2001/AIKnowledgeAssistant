import ai_knowledge_assistant.main as app_module
from ai_knowledge_assistant.answer_graph import build_answer_graph
from ai_knowledge_assistant.answering import AnswerDraft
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
            answer="Within 14 days of checkout.", cited_chunk_ids=[202]
        ),
        rewrite=str,
        min_score=0.35
    )

    def run_test_graph(text: str, * , request_id: str):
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