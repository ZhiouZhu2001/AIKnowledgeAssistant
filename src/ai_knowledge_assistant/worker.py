"""Run one keyword research job at a time outside the API process."""
import logging
from math import ceil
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

logger = logging.getLogger(__name__)


def quoted(text: str) -> str:
    # Indented Markdown code blocks keep PDF content and filenames inert.
    return "\n".join("    " + line for line in text.split("\n"))


def search_details(job, queries):
    settings = job["thresholds"]
    description = (f"{job['mode'].title()} mode. Minimum cosine similarity {settings['similarity']}. "
                   f"Minimum relevance {settings['relevance']}. Direct matches are preserved."
                   if settings else f"Minimum cosine similarity {SEMANTIC_MIN}.")
    lines = [
        "## Search phrases",
        description,
    ]
    for label in dict.fromkeys(q["label"] for q in queries):
        phrases = [q["phrase"] for q in queries if q["label"] == label]
        lines.append(quoted(label + " -> " + " / ".join(dict.fromkeys(phrases))))
    return lines


def render(job, hits, coverage, queries):
    names = {doc["document_id"]: doc["filename"] for doc in job["scope"]}
    lines = [
        "# Keyword research", quoted(job["keyword"]),
        f"Created {job['created_at'].isoformat()}",
        "## Confirmed PDFs",
        quoted("\n".join(f"#{key}  {name}" for key, name in names.items())),
        *coverage,
        "## Keyword index",
    ]
    for index, label in enumerate(terms(job["keyword"]), 1):
        lines.extend([f"### Keyword {index}", quoted(label)])
        references = [
            f"Finding {number} · {', '.join(sorted(hit['matches'][label]))}"
            for number, hit in enumerate(hits, 1) if label in hit["matches"]
        ]
        lines.extend(references or ["No matches in the searched pages. See retrieval coverage for gaps."])

    lines.extend(search_details(job, queries))
    lines.append(f"## Matching excerpts ({len(hits)})")
    if any(reason.startswith("Related ") for hit in hits
           for reasons in hit["matches"].values() for reason in reasons):
        lines.append("Related results may include allowances or spending limits. "
                     "Check the original wording before treating an amount as a price.")
    for number, hit in enumerate(hits, 1):
        doc_id = hit["document_id"]
        pages = ", ".join(map(str, sorted(hit["pages"])))
        location = ("Page " if len(hit["pages"]) == 1 else "Pages ") + pages
        origin = " · OCR" if hit["ocr"] else ""
        if hit["ocr"] and len(hit["pages"]) > 1:
            origin += " on " + ", ".join(map(str, sorted(hit["ocr"])))
        reasons = set().union(*hit["matches"].values())
        match = ", ".join(sorted(reasons))
        lines.extend([
            f"### Finding {number} · PDF #{doc_id} · {location}{origin} · {match}",
            quoted("\n".join(f"{term}: {', '.join(sorted(types))}" for term, types in hit["matches"].items())),
            quoted(names[doc_id] + "\n" + hit["content"]),
        ])
        for entry in hit.get("review", []):
            outcome = "accepted" if entry["accepted"] else "semantic match rejected, other match retained"
            lines.append(quoted(f"Review of {entry['term']} - {entry['relation']} "
                                f"({entry['score']:.2f}), {outcome}. {entry['explanation']}"))
    return "\n\n".join(lines)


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


def generate(db, cursor, job):
    usage = Usage(cursor, job)
    if job["decision"] == "approved":
        return finish(cursor, job, usage, **job["checkpoint"])

    # Avoid charging for stale selections, then detect changes during retrieval.
    with db.transaction():
        validate_scope(db, job["scope"])
    queries = prepare(terms(job["keyword"]), usage)
    progress(cursor, job, "Searching PDFs", 1)
    with usage.stage("Retrieval"), db.transaction():
        hits, searched = search(cursor, job, queries)
        documents = validate_scope(db, job["scope"])
    if not any(searched.values()):
        return "failed", None, "No searchable text in the confirmed PDFs. Reindex them and retry."
    coverage = coverage_lines(documents, searched)
    cursor.execute("UPDATE research_reports SET candidate_count = %s WHERE id = %s",
                   (len(hits), job["id"]))
    count = sum(map(len, searched.values()))
    if len(hits) > 100:
        snapshot = {
            "hits": [{**hit, "pages": sorted(hit["pages"]), "ocr": sorted(hit["ocr"]),
                      "matches": {term: sorted(types) for term, types in hit["matches"].items()}}
                     for hit in hits],
            "coverage": coverage, "count": count,
            "queries": [{"label": q["label"], "phrase": q["phrase"]} for q in queries],
        }
        items = candidates(hits) if job["mode"] else []
        projection = {"passage_tokens": sum(ceil(len(hit["content"]) / 4) for hit in hits),
                      "review_tokens": sum(ceil(len(item["text"]) / 4) for item in items),
                      "additional_requests": sum(1 for _ in batches(items))}
        cursor.execute("""
            UPDATE research_reports SET checkpoint = %s, projection = %s,
                status = 'awaiting_approval', stage = 'Awaiting approval'
            WHERE id = %s
        """, (Jsonb(snapshot), Jsonb(projection), job["id"]))
        return "awaiting_approval", None, None
    return finish(cursor, job, usage, hits, coverage, queries, count)


def finish(cursor, job, usage, hits, coverage, queries, count=None):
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
    progress(cursor, job, "Preparing report", 2)
    with usage.stage("Assembly"):
        return "completed", render(job, hits, coverage, queries), None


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
