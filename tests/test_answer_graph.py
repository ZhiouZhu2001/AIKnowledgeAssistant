from dataclasses import replace

import pytest

from ai_knowledge_assistant.answer_graph import build_answer_graph
from ai_knowledge_assistant.answering import AnswerDraft, ChatModelTimeoutError
from ai_knowledge_assistant.storage import SearchHit
from ai_knowledge_assistant.retrieval import EmptyKnowledgeBaseError


def test_answer_graph_returns_answer_with_source() -> None:
    question = "When must I submit hotel receipts?"
    hit = SearchHit(
        chunk_id=202,
        document_id=2,
        filename="receipts-sample.pdf",
        page_number=2,
        content="Submit itemized hotel receipts within 14 days of checkout.",
        score=0.8,
    )

    def retrieve(received_question: str) -> list[SearchHit]:
        assert received_question == question
        return [hit]

    def generate(received_question: str, hits: list[SearchHit]) -> AnswerDraft:
        assert received_question == question
        assert hits == [hit]
        return AnswerDraft(
            status='answered',
            answer = "Within 14 days of checkout.",
            cited_chunk_ids=[202],
        )
    
    def unexpected_rewrite(_question: str) -> str:
        raise AssertionError("The first search already found evidence")

    graph = build_answer_graph(retrieve, generate, rewrite=unexpected_rewrite, min_score=0.50)
    result = graph.invoke({"question": question})["result"]

    assert result.answer == "Within 14 days of checkout."
    assert [(c.filename, c.page_number) for c in result.citations] == [
        ("receipts-sample.pdf", 2),
    ]

@pytest.mark.parametrize(
    ("second_score", "expected_status"),
    [(0.8, "answered"), (0.3, "insufficient_evidence")],
)
def test_answer_graph_rewrites_at_most_once(second_score, expected_status) -> None:
    question = "When must I submit hotel receipts?"
    rewritten_query = "deadline for itemized hotel receipts after checkout"
    weak_hit = SearchHit(
        202, 2, "receipts-sample.pdf", 2, "Receipts are due within 14 days.", 0.2
    )
    second_hit = replace(weak_hit, score=second_score)
    queries = []
    rewrites = []

    def retrieve(query: str) -> list[SearchHit]:
        queries.append(query)
        return [weak_hit if query == question else second_hit]
    
    def rewrite(text: str) -> str:
        rewrites.append(text)
        return rewritten_query

    def generate(text: str, hits: list[SearchHit]) -> AnswerDraft:
        assert expected_status == "answered"
        assert text == question
        assert hits == [second_hit]
        return AnswerDraft(status='answered',answer="within 14 days.", cited_chunk_ids=[202])

    graph = build_answer_graph(retrieve, generate, rewrite=rewrite, min_score=0.50)
    state = graph.invoke({"question": question})
    
    assert queries == [question, rewritten_query]
    assert rewrites == [question]
    assert state["status"] == expected_status
    if expected_status == "answered":
        assert state["result"].citations[0].chunk_id == 202
    else:
        assert "result" not in state

@pytest.mark.parametrize("empty_library", [True, False])
def test_answer_graph_distinguishes_empty_library_from_timeout(empty_library) -> None:
    def retrieve(_query: str) -> list[SearchHit]:
        if empty_library:
            raise EmptyKnowledgeBaseError("Upload a PDF first")
        return []

    def rewrite(_question: str) -> str:
        raise ChatModelTimeoutError("Question rewrite timed out")
    
    def generate(_question: str, _hits: list[SearchHit]) -> AnswerDraft:
        pytest.fail("This path should not generate an answer")

    graph = build_answer_graph(retrieve, generate, rewrite=rewrite, min_score=0.5)  

    if empty_library:
        state = graph.invoke({"question": "When are hotel receipts due?"})
        assert state["status"] == "empty_knowledge_base"
        assert "result" not in state
    else:
        with pytest.raises(ChatModelTimeoutError, match="Question rewrite timed out"):
            graph.invoke({"question": "When are hotel receipts due?"})
