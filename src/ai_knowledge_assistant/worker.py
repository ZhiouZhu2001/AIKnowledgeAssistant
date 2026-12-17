"""Run one keyword research job at a time outside the API process."""
import logging
from math import ceil
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context
from time import sleep

from psycopg import Connection, OperationalError
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .hybrid import SEMANTIC_MIN, RetrievalError, prepare, retrieve
from .keywords import terms
from .passages import passages
from .relevance import assess, batches, candidates
from .report_coverage import coverage_lines
from .storage import connect_database, list_indexed_documents
from .usage import Usage
from .synthesis import choose_language, summarize, validate
from .report_markdown import render, search_details

logger = logging.getLogger(__name__)


def search(cursor, job, queries):
    ids = [doc["document_id"] for doc in job["scope"]]
    labels = terms(job["keyword"])
    with cursor.connection.cursor(name="research_chunks", row_factory=dict_row) as chunks:
        retrieve(chunks, ids, queries, (job["thresholds"] or {}).get("similarity", SEMANTIC_MIN))
        searched = {doc_id: set() for doc_id in ids}

        def track_pages():
            for chunk in chunks:
                if not chunk["content"].strip():
                    continue
                searched[chunk["document_id"]].add(chunk["page_number"])
                yield chunk

        hits = passages(track_pages(), labels, queries)
        return hits, searched


def validate_scope(db, scope):
    documents = list_indexed_documents(db, [doc["document_id"] for doc in scope])
    current = {doc.document_id: doc.revision for doc in documents}
    if not current:
        raise RetrievalError("No searchable PDFs remain. Review the Library and resubmit.")
    changed = [doc["filename"] for doc in scope
               if current.get(doc["document_id"]) != doc["revision"]]
    if changed:
        raise RetrievalError("Source changed or unavailable. Review and resubmit: " + ", ".join(changed))
    return documents


def progress(cursor, job, stage, count):
    cursor.execute("""
        UPDATE research_reports SET stage = %s, completed_count = %s
        WHERE id = %s AND status = 'running'
    """, (stage, count, job["id"]))


def collect(db, cursor, job, usage):
    # Avoid charging for stale selections, then detect changes during retrieval.
    with db.transaction():
        validate_scope(db, job["scope"])
    queries = prepare(terms(job["keyword"]), usage)
    progress(cursor, job, "Searching PDFs", 1)
    with usage.stage("Retrieval"), db.transaction():
        hits, searched = search(cursor, job, queries)
        documents = validate_scope(db, job["scope"])
    if not any(searched.values()):
        raise RetrievalError("No searchable text in the confirmed PDFs. Reindex them and retry.")
    coverage = coverage_lines(documents, searched)
    cursor.execute("UPDATE research_reports SET candidate_count = %s WHERE id = %s",
                   (len(hits), job["id"]))
    count = sum(map(len, searched.values()))
    return dict(hits=hits, coverage=coverage, queries=queries, count=count)


def approval(cursor, job, hits, coverage, queries, count=None):
    if len(hits) > 100 and job["decision"] != "approved":
        snapshot = {
            "hits": [{**hit, "pages": sorted(hit["pages"]), "ocr": sorted(hit["ocr"]),
                      "matches": {term: sorted(types) for term, types in hit["matches"].items()}}
                     for hit in hits],
            "coverage": coverage, "count": count,
            "queries": [{"label": q["label"], "phrase": q["phrase"]} for q in queries],
        }
        items = candidates(hits) if job["mode"] else []
        writing = 2 * ceil(len(hits) / 8) if job["language"] else 0
        projection = {"writing_requests": writing,"passage_tokens": sum(ceil(len(hit["content"]) / 4) for hit in hits),
                      "review_tokens": sum(ceil(len(item["text"]) / 4) for item in items),
                      "additional_requests": writing + sum(1 for _ in batches(items))}
        cursor.execute("""
            UPDATE research_reports SET checkpoint = %s, projection = %s,
                status = 'awaiting_approval', stage = 'Awaiting approval'
            WHERE id = %s
        """, (Jsonb(snapshot), Jsonb(projection), job["id"]))
        return "awaiting_approval", None, None
    return None


def review(cursor, job, usage, hits, coverage, queries, count=None):
    items = candidates(hits) if job["mode"] else []
    if items:
        progress(cursor, job, "Reviewing relevance", 2)
        for records in assess(hits, items, job["thresholds"]["relevance"], usage):
            cursor.execute("""
                UPDATE research_reports SET judgments = COALESCE(judgments, '[]'::jsonb) || %s
                WHERE id = %s
            """, (Jsonb(records), job["id"]))
        hits = [hit for hit in hits if hit["matches"]]
    if not hits:
        pages = "page" if count == 1 else "pages"
        message = f"No matches in the {count} {pages} searched. This result excludes any unsearched pages."
        if items:
            message += " No candidate passed relevance review."
        return "no_matches", None, "\n\n".join([message, *coverage, *search_details(job, queries)])
    return dict(hits=hits, coverage=coverage, queries=queries)


class Run(TypedDict, total=False):
    evidence: dict
    result: tuple | None
    language: str | None
    claims: list
    accepted: dict


def generate(db, cursor, job):
    usage = Usage(cursor, job)
    graph = StateGraph(Run)

    def retrieve_passages(state):
        evidence = job["checkpoint"] if job["decision"] == "approved" else collect(db, cursor, job, usage)
        return {"evidence": evidence}

    def gate(state):
        return {"result": approval(cursor, job, **state["evidence"])}

    def relevance(state):
        result = review(cursor, job, usage, **state["evidence"])
        return {"result": result} if isinstance(result, tuple) else {"evidence": result}

    def draft(state):
        if not job["language"]:
            return {"language": None, "claims": []}
        progress(cursor, job, "Summarizing passages", 2)
        language = choose_language(job, state["evidence"]["hits"])
        cursor.execute("UPDATE research_reports SET report_language = %s WHERE id = %s",
                       (language, job["id"]))
        return {"language": language, "claims": summarize(state["evidence"]["hits"], language, usage)}

    def verify(state):
        progress(cursor, job, "Checking citations", 2)
        return {"accepted": validate(state["evidence"]["hits"], state["claims"], state["language"], usage)}

    def assemble(state):
        progress(cursor, job, "Preparing report", 2)
        with usage.stage("Assembly"):
            markdown = render(job, **state["evidence"], accepted=state["accepted"], language=state["language"])
        return {"result": ("completed", markdown, None)}

    for node in (retrieve_passages, gate, relevance, draft, verify, assemble):
        graph.add_node(node)
    graph.add_edge(START, "retrieve_passages")
    graph.add_edge("retrieve_passages", "gate")
    graph.add_conditional_edges("gate", lambda state: END if state["result"] else "relevance")
    graph.add_conditional_edges("relevance", lambda state: END if state["result"] else "draft")
    graph.add_edge("draft", "verify")
    graph.add_edge("verify", "assemble")
    graph.add_edge("assemble", END)
    with tracing_context(enabled=False):
        return graph.compile().invoke({"result": None})["result"]


# A session lock spans committed progress updates and is released on disconnect.
QUEUE_LOCK = 13005210


def process_next(db: Connection) -> bool:
    with db.cursor(row_factory=dict_row) as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s) AS acquired", (QUEUE_LOCK,))
        if not cursor.fetchone()["acquired"]:
            return False
        try:
            return run_one(db, cursor)
        finally:
            if not db.closed:
                cursor.execute("SELECT pg_advisory_unlock(%s)", (QUEUE_LOCK,))


def run_one(db, cursor):
    # Only the lock owner may recover a lost worker. Keep its last stage and evidence.
    cursor.execute("""
        UPDATE research_reports SET status = 'failed',
            diagnostic = concat_ws(E'\\n', diagnostic,
                'Worker interrupted. Review the last stage before a manual retry. No automatic retry was started.')
        WHERE status = 'running'
    """)
    cursor.execute("""
        UPDATE research_reports SET status = 'running',
            stage = CASE WHEN decision = 'approved' THEN 'Preparing report' ELSE 'Expanding keywords' END,
            completed_count = CASE WHEN decision = 'approved' THEN 2 ELSE 0 END, total_count = 3
        WHERE id = (SELECT id FROM research_reports WHERE status = 'queued'
                    ORDER BY created_at, id LIMIT 1 FOR UPDATE)
        RETURNING *
    """)
    job = cursor.fetchone()
    if job is None:
        return False
    try:
        status, markdown, diagnostic = generate(db, cursor, job)
        if status == "awaiting_approval":
            return True
    except OperationalError:
        raise
    except RetrievalError as exc:
        logger.error("Search failed request_id=%s cause=%s", job["request_id"], type(exc.__cause__).__name__)
        status, markdown, diagnostic = "failed", None, str(exc)
    except Exception as exc:
        logger.error("Report processing failed request_id=%s error=%s",
                     job["request_id"], type(exc).__name__)
        status, markdown = "failed", None
        diagnostic = ("Report processing failed during retrieval or report assembly. "
                      "Retry or check worker logs with the request ID.")
    cursor.execute(
        """
        UPDATE research_reports SET status = %s, markdown = %s, diagnostic = %s, checkpoint = NULL,
            stage = CASE WHEN %s THEN stage ELSE 'Finished' END,
            completed_count = CASE WHEN %s THEN completed_count ELSE total_count END
        WHERE id = %s
        """,
        (status, markdown, diagnostic, status == "failed", status == "failed", job["id"]),
    )
    return True


def main():
    while True:
        try:
            with connect_database() as db:
                while True:
                    if not process_next(db):
                        sleep(1)
        except OperationalError:
            logger.warning("Database unavailable. Retrying in five seconds.")
            sleep(5)


if __name__ == "__main__":
    main()
