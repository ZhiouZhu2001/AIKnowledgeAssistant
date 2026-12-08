from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from langsmith import tracing_context

from ai_knowledge_assistant import langsmith_trace
from ai_knowledge_assistant.answer_graph import build_answer_graph
from ai_knowledge_assistant.answering import AnswerDraft, ChatModelTimeoutError
from ai_knowledge_assistant.storage import SearchHit

PRIVATE_MARKER = "TRACE_PRIVATE_5940"

def replay_answer_trace(request_id: str, *, fail_generation: bool):
    rewritten = "itemized hotel receipt deadline"

    def retrieve(query: str) -> list[SearchHit]:
        score = 0.8 if query == rewritten else 0.2
        return [SearchHit(
            202, 2, "receipts-sample.pdf", 2,
            f"Receipts are due within 14 days. {PRIVATE_MARKER}", score,
        )]

    def generate(_question: str, _hits: list[SearchHit]) -> AnswerDraft:
        if fail_generation:
            raise ChatModelTimeoutError(PRIVATE_MARKER)
        return AnswerDraft(status='answered',answer="Within 14 days.", cited_chunk_ids=[202])
    
    with (
        langsmith_trace.capture_answer_trace(request_id) as events,
        tracing_context(enabled=False, parent=False),
    ):
        assert events is not None, "Enable the manual LangSmith trace"
        graph = build_answer_graph(
            retrieve,
            generate,
            rewrite=lambda _question: rewritten,
            min_score=0.35,
            request_id=request_id,
            node_events=events,
        )
        try:
            return graph.invoke({
                "question": f"When are receipts due?  {PRIVATE_MARKER}"
            })
        finally:
            if events:
                events[0]["question"] = PRIVATE_MARKER
                events[0]["embedding"] = [42.0]


@pytest.mark.parametrize("fail_generation", [False, True])
def test_langsmith_trace_filters_payload(monkeypatch, fail_generation) -> None:
    monkeypatch.setenv("KNOWLEDGE_LANGSMITH_ENABLED", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "test-placeholder")
    monkeypatch.setenv("LANGSMITH_AGENT_ID", "ai-knowledge-assistant")
    monkeypatch.setenv("LANGSMITH_AGENT_ENVIRONMENT", "local")

    exported = []
    client = SimpleNamespace(create_run=lambda **payload: exported.append(payload))
    monkeypatch.setattr(langsmith_trace, "get_trace_client", lambda: client)
    request_id = uuid4().hex

    if fail_generation:
        with pytest.raises(ChatModelTimeoutError):
            replay_answer_trace(request_id, fail_generation=True)
    else:
        state = replay_answer_trace(request_id, fail_generation=False)
        assert state["status"] == "answered"

    run, = exported
    assert run["id"] == UUID(request_id)
    assert run["extra"]["metadata"]["request_id"] == request_id
    assert run["inputs"] == {}
    assert run["error"] == ("ChatModelTimeoutError" if fail_generation else None)

    nodes = run["outputs"]["nodes"]
    assert [node["decision"] for node in nodes if node["node"] == "route"] == [
        "rewrite", "generate",
    ]
    assert "question" not in nodes[0]
    assert "embedding" not in nodes[0]
    assert PRIVATE_MARKER not in repr(run)