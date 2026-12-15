from collections.abc import Callable
from typing import Literal
import json
import logging
from contextlib import contextmanager
from time import perf_counter

from langgraph.graph import START, END, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langsmith import tracing_context
from typing_extensions import NotRequired, TypedDict

from .retrieval import EmptyKnowledgeBaseError, retrieve_chunks
from .answering import AnswerDraft, GroundedAnswer, resolve_answer, create_chat_model,generate_answer_draft, rewrite_question
from .storage import SearchHit, connect_database
from .langsmith_trace import capture_answer_trace

class AnswerState(TypedDict):
    question: str
    hits: NotRequired[list[SearchHit]]
    draft: NotRequired[AnswerDraft]
    result: NotRequired[GroundedAnswer]
    rewritten_query: NotRequired[str]
    status: NotRequired[Literal["answered", "insufficient_evidence", "empty_knowledge_base"]]

node_logger = logging.getLogger("uvicorn.error.answer")

@contextmanager
def log_answer_node(
    request_id: str | None,
    node: str,
    node_events: list[dict[str, object]] | None = None,
):
    event: dict[str, object] = {
        "event": "answer_node",
        "request_id": request_id,
        "node": node,
        "outcome": "ok",
    }
    started_at = perf_counter()
    try:
        yield event
    except Exception as exc:
        event["outcome"] = "error"
        event["error_type"] = type(exc).__name__
        raise
    finally:
        if request_id is not None:
            event["duration_ms"] = round((perf_counter() - started_at) * 1000, 1)
            level = logging.ERROR if "error_type" in event else logging.INFO
            node_logger.log(level,"%s", json.dumps(event))
            if node_events is not None:
                node_events.append(event.copy())

def build_answer_graph(
    retrieve: Callable[[str], list[SearchHit]],
    generate: Callable[[str, list[SearchHit]], AnswerDraft],
    *, 
    rewrite: Callable[[str],str], 
    min_score: float,
    request_id: str | None = None,
    node_events: list[dict[str, object]] | None = None
) -> CompiledStateGraph:
    def retrieve_node(state: AnswerState) -> dict[str, AnswerDraft]:
        query = state.get("rewritten_query", state["question"])
        with log_answer_node(request_id, "retrieve", node_events) as event:
            event["attempt"] = 2 if "rewritten_query" in state else 1
            try:
                hits = retrieve(query)
            except EmptyKnowledgeBaseError:
                event["outcome"] = "empty_knowledge_base"
                event["candidate_count"] = 0
                event["scores"] = []
                return {"hits": [], "status": "empty_knowledge_base"}

            event["candidate_count"] = len(hits)
            event["scores"] = [round(hit.score, 4) for hit in hits]
            return {"hits": hits}

    def after_retrieve(
        state: AnswerState,
    ) -> Literal["generate", "rewrite", "insufficient", "empty"]:
        with log_answer_node(request_id, "route", node_events) as event:
            if state.get("status") == "empty_knowledge_base":
                decision = "empty"
            elif any(hit.score >= min_score for hit in state["hits"]):
                decision = "generate"
            elif "rewritten_query" in state:
                decision = "insufficient"
            else:
                decision = "rewrite"
            
            event["decision"] = decision
            event["min_score"] = min_score
            return decision


    def rewrite_node(state: AnswerState):
        with log_answer_node(request_id, "rewrite", node_events):
            return {"rewritten_query": rewrite(state["question"])}

    def generate_node(state: AnswerState) -> dict[str, AnswerDraft]:
        with log_answer_node(request_id, "generate", node_events):
            return {"draft": generate(state["question"], state["hits"])}
    
    def validate_node(state: AnswerState) -> dict[str, GroundedAnswer]:
        with log_answer_node(request_id, "validate", node_events):
            return {"result": resolve_answer(state["draft"], state["hits"]), "status": "answered",}

    def insufficient_node(_state: AnswerState):
        with log_answer_node(request_id, "insufficient", node_events):
            return {"status": "insufficient_evidence"}

    graph = StateGraph(AnswerState)
    graph.add_node("retrieve", retrieve_node)
    graph.add_node("rewrite", rewrite_node)
    graph.add_node("generate", generate_node)
    graph.add_node("validate", validate_node)
    graph.add_node("insufficient", insufficient_node)

    graph.add_edge(START, "retrieve")
    graph.add_conditional_edges(
        "retrieve", 
        after_retrieve,
        {
            "generate": "generate",
            "rewrite": "rewrite",
            "insufficient": "insufficient",
            "empty": END
        })
    graph.add_edge("rewrite", "retrieve")
    graph.add_edge("generate","validate")
    graph.add_edge("validate",END)
    graph.add_edge("insufficient", END)
    return graph.compile()


def run_answer_graph(
    question: str, request_id: str | None = None, *,
    document_ids: list[int] | None = None,
    document_revisions: dict[int, str] | None = None,
) -> AnswerState:
    with (
        capture_answer_trace(request_id) as node_events,
        tracing_context(enabled=False, parent=False),
        connect_database() as connection,
        ):
        def retrieve(query: str) -> list[SearchHit]:
            return retrieve_chunks(
                connection, query, top_k=3,
                document_ids=document_ids, document_revisions=document_revisions,
            )
        
        def generate(original: str, hits: list[SearchHit]) -> AnswerDraft:
            return generate_answer_draft(original, hits, create_chat_model())
        
        def rewrite(original: str) -> str:
            return rewrite_question(original, create_chat_model())

        graph = build_answer_graph(
            retrieve,
            generate,
            rewrite=rewrite,
            min_score=0.35,
            request_id=request_id,
            node_events=node_events,
        )

        return graph.invoke({"question": question})