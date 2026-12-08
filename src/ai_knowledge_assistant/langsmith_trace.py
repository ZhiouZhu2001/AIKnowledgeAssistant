import logging
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import lru_cache
from uuid import UUID

from langsmith import Client, agent_address

logger = logging.getLogger("uvicorn.error.trace")

NODE_FIELDS = (
    "node", "outcome", "duration_ms", "attempt", 
    "candidate_count", "scores", "error_type", "decision", "min_score"
)

@lru_cache(maxsize=1)
def get_trace_client() -> Client:
    return Client(
        timeout_ms=3000,
        auto_bash_tracing=False,
        omit_traced_runtime_info=True,
    )


@contextmanager
def capture_answer_trace(request_id: str | None):
    agent_id = os.getenv('LANGSMITH_AGENT_ID')
    environment = os.getenv('LANGSMITH_AGENT_ENVIRONMENT')
    if (
        request_id is None
        or os.getenv("KNOWLEDGE_LANGSMITH_ENABLED") != "true"
        or not os.getenv("LANGSMITH_API_KEY")
        or not agent_id
        or not environment
    ):
        yield None
        return

    nodes: list[dict[str, object]] = []
    started_at = datetime.now(timezone.utc)
    error_type: str | None = None
    try:
        yield nodes
    except Exception as exc:
        error_type = type(exc).__name__
        raise
    finally:
        try:
            get_trace_client().create_run(
                id=UUID(request_id),
                name="pdf_answer",
                run_type="chain",
                address=agent_address(agent_id, environment),
                start_time=started_at,
                end_time=datetime.now(timezone.utc),
                inputs={},
                outputs={
                    "nodes": [
                        {
                            field: node[field] for field in NODE_FIELDS if field in node
                        }
                        for node in nodes
                    ]
                },
                extra = {"metadata": {"request_id": request_id}},
                error=error_type
            )
        except Exception as exc:
            logger.warning(
                "LangSmith export failed for %s (%s)", request_id, type(exc).__name__
            )