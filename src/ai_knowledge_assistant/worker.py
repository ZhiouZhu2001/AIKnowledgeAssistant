"""Run one keyword research job at a time outside the API process."""
import logging
from math import ceil
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from .lifecycle import retains_work
from langsmith import tracing_context
from time import sleep

from psycopg import Connection, OperationalError
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .hybrid import SEMANTIC_MIN, RetrievalError, prepare, retrieve
from .keywords import terms
from .manifest import configuration, fingerprint
from .passages import passages
from .relevance import assess, batches, candidates
from .report_coverage import coverage_lines
from .storage import connect_database, list_indexed_documents
from .usage import Usage
from .recovery import incomplete, save, verified
from .synthesis import Claim, choose_language, summarize, validate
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
    job["stage"] = stage
    cursor.execute("""
        UPDATE research_reports SET stage = %s, completed_count = %s
        WHERE id = %s AND status = 'running'
    """, (stage, count, job["id"]))


def collect(db, cursor, job, usage):
    # Avoid charging for stale selections, then detect changes during retrieval.
    with db.transaction():
        validate_scope(db, job["scope"])

    def checkpoint(stage=None, **changes):
        if stage:
            progress(cursor, job, stage, 1)
        if changes:
            if "expansion" in changes and job["manifest"]:
                job["manifest"]["expansions"] = changes["expansion"] or []
                cursor.execute("UPDATE research_reports SET manifest = %s WHERE id = %s",
                               (Jsonb(job["manifest"]), job["id"]))
            save(cursor, job, **changes)

    queries = prepare(terms(job["keyword"]), usage, job["recovery"], checkpoint)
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
    snapshot = {
        "hits": [{**hit, "pages": sorted(hit["pages"]), "ocr": sorted(hit["ocr"]),
                  "matches": {term: sorted(types) for term, types in hit["matches"].items()}}
                 for hit in hits],
        "coverage": coverage, "count": count,
        "queries": [{key: q[key] for key in ("label", "phrase", "language")} for q in queries],
    }
    cursor.execute("UPDATE research_reports SET checkpoint = %s, judgments = NULL, recovery = '{}' WHERE id = %s",
                   (Jsonb(snapshot), job["id"]))
    job["judgments"] = None
    job["checkpoint"] = snapshot
    job["recovery"] = {}
    return snapshot


def approval(cursor, job, hits, coverage, queries, count=None):
    if len(hits) > 100 and job["decision"] != "approved":
        items = candidates(hits) if job["mode"] else []
        writing = 2 * ceil(len(hits) / 8) if job["language"] else 0
        projection = {"writing_requests": writing, "passage_tokens": sum(ceil(len(hit["content"]) / 4) for hit in hits),
                      "review_tokens": sum(ceil(len(item["text"]) / 4) for item in items),
                      "additional_requests": writing + sum(1 for _ in batches(items))}
        cursor.execute("""
            UPDATE research_reports SET projection = %s,
                status = 'awaiting_approval', stage = 'Awaiting approval'
            WHERE id = %s AND NOT cancel_requested
        """, (Jsonb(projection), job["id"]))
        if not cursor.rowcount:
            raise RetrievalError("Cancelled")
        return "awaiting_approval", None, None
    return None


def review(cursor, job, usage, hits, coverage, queries, count=None):
    items = candidates(hits) if job["mode"] else []
    if items:
        progress(cursor, job, "Reviewing relevance", 2)
        previous = job["judgments"] or []
        for record in previous:
            hit = hits[record["id"] - 1]
            if not record["accepted"]:
                hit["matches"][record["term"]].remove("Semantic match")
            if record["retained"]:
                hit.setdefault("review", []).append(record)
            else:
                del hit["matches"][record["term"]]
        # JSONB may reorder keyword keys when the snapshot is loaded again.
        reviewed = {(row["id"], row["term"]) for row in previous}
        pending = [row for row in items if (row["id"], row["term"]) not in reviewed]
        for records in assess(hits, pending, job["thresholds"]["relevance"], usage):
            previous.extend(records)
            job["judgments"] = previous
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
    accepted: dict


def generate(db, cursor, job):
    if job["fingerprint"]:
        current = configuration(job["keyword"], job["language"], job["mode"], job["scope"])
        if fingerprint(current) != job["fingerprint"]:
            raise RetrievalError("Report configuration changed. Review the settings and submit a new report.")
    usage = Usage(cursor, job)
    graph = StateGraph(Run)

    def retrieve_passages(state):
        if "evidence" in job["recovery"]:
            return {"evidence": job["recovery"]["evidence"]}
        evidence = job["checkpoint"] or collect(db, cursor, job, usage)
        return {"evidence": evidence}

    def gate(state):
        if "evidence" in job["recovery"]:
            return {"result": None}
        return {"result": approval(cursor, job, **state["evidence"])}

    def relevance(state):
        if "evidence" in job["recovery"]:
            return {}
        result = review(cursor, job, usage, **state["evidence"])
        if isinstance(result, dict):
            save(cursor, job, evidence=result)
        return {"result": result} if isinstance(result, tuple) else {"evidence": result}

    def write_findings(state):
        if not job["language"]:
            return {"language": None, "accepted": {}}
        hits = state["evidence"]["hits"]
        language = job["report_language"] or choose_language(job, hits)
        job["report_language"] = language
        if job["manifest"]:
            job["manifest"]["resolved_language"] = language
        cursor.execute("UPDATE research_reports SET report_language = %s, manifest = %s WHERE id = %s",
                       (language, Jsonb(job["manifest"]), job["id"]))
        saved = job["recovery"]
        accepted = verified(saved)
        offset = saved.get("done", 0)
        for group in batches(hits[offset:]):
            if saved.get("draft") is None:
                progress(cursor, job, "Summarizing passages", 2)
                claims = summarize(group, language, usage)
                save(cursor, job, draft=[item.model_dump() for item in claims])
            else:
                claims = [Claim.model_validate(item) for item in saved["draft"]]
            progress(cursor, job, "Checking citations", 2)
            for number, claim in validate(group, claims, language, usage).items():
                key = offset + number
                accepted[key] = claim.model_copy(update={"passage": key})
            offset += len(group)
            save(cursor, job, done=offset, draft=None,
                 verified=[claim.model_dump() for claim in accepted.values()])
        return {"language": language, "accepted": accepted}

    def assemble(state):
        progress(cursor, job, "Preparing report", 2)
        with usage.stage("Assembly"):
            markdown = render(job, **state["evidence"], accepted=state["accepted"], language=state["language"])
        return {"result": ("completed", markdown, None)}

    for node in (retrieve_passages, gate, relevance, write_findings, assemble):
        graph.add_node(node)
    graph.add_edge(START, "retrieve_passages")
    graph.add_edge("retrieve_passages", "gate")
    graph.add_conditional_edges("gate", lambda state: END if state["result"] else "relevance")
    graph.add_conditional_edges("relevance", lambda state: END if state["result"] else "write_findings")
    graph.add_edge("write_findings", "assemble")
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
    cursor.execute("SELECT * FROM research_reports WHERE status = 'running'")
    for lost in cursor.fetchall():
        outcome = incomplete(lost, "Worker interrupted. A manual retry is required.", "interrupted")
        finish(cursor, lost, "failed", *outcome[1:])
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
        status, markdown, diagnostic = incomplete(job, str(exc))
    except Exception as exc:
        logger.error("Report processing failed request_id=%s error=%s",
                     job["request_id"], type(exc).__name__)
        status, markdown, diagnostic = incomplete(job, "Report processing failed.")
    finish(cursor, job, status, markdown, diagnostic)
    return True


def finish(cursor, job, status, markdown, diagnostic):
    with cursor.connection.transaction():
        cursor.execute("SELECT cancel_requested FROM research_reports WHERE id = %s FOR UPDATE",
                       (job["id"],))
        if cursor.fetchone()["cancel_requested"]:
            status, markdown, diagnostic = incomplete(job, "Cancelled by reader.", "cancelled")
        if job["manifest"] and job["checkpoint"]:
            job["manifest"]["expansions"] = job["checkpoint"]["queries"]
        keep = retains_work(status, job["decision"])
        cursor.execute("""
            UPDATE research_reports SET status = %s, markdown = %s, diagnostic = %s,
                manifest = %s, evidence = %s,
                checkpoint = CASE WHEN %s THEN checkpoint END,
                recovery = CASE WHEN %s THEN recovery ELSE '{}'::jsonb END,
                stage = CASE WHEN %s THEN stage ELSE 'Finished' END,
                completed_count = CASE WHEN %s THEN completed_count ELSE total_count END
            WHERE id = %s
        """, (status, markdown, diagnostic, Jsonb(job["manifest"]), Jsonb(job["evidence"]),
              keep, keep, keep, keep, job["id"]))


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
