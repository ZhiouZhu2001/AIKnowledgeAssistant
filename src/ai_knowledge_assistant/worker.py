"""Run one literal research job at a time outside the API process."""
import logging
from time import sleep

from psycopg import Connection, OperationalError
from psycopg.rows import dict_row

from .storage import connect_database, list_indexed_documents

logger = logging.getLogger(__name__)


def quoted(text: str) -> str:
    # Indented Markdown code blocks keep PDF content and filenames inert.
    return "\n".join("    " + line for line in text.split("\n"))


def render(job, hits):
    names = {doc["document_id"]: doc["filename"] for doc in job["scope"]}
    lines = [
        "# Keyword research", quoted(job["keyword"]),
        f"Created {job['created_at'].isoformat()}",
        "## Confirmed PDFs",
        quoted("\n".join(f"#{key}  {name}" for key, name in names.items())),
        f"## Matching excerpts ({len(hits)})",
    ]
    for hit in hits:
        doc_id = hit["document_id"]
        origin = " · OCR" if hit["source"] == "ocr" else ""
        lines.extend([
            f"### PDF #{doc_id} · Page {hit['page_number']}{origin}",
            quoted(names[doc_id] + "\n" + hit["content"]),
        ])
    return "\n\n".join(lines)


def search(cursor, job):
    ids = [doc["document_id"] for doc in job["scope"]]
    cursor.execute(
        """
        SELECT document_id, page_number, source, content
        FROM document_chunks
        WHERE document_id = ANY(%s::bigint[])
          AND strpos(lower(content), lower(%s)) > 0
        ORDER BY document_id, page_number, chunk_index
        """,
        (ids, job["keyword"]),
    )
    return cursor.fetchall()


def generate(db, cursor, job):
    hits = search(cursor, job)
    # Revalidate after reading evidence so a concurrent reindex cannot slip through.
    ids = [doc["document_id"] for doc in job["scope"]]
    current = {doc.document_id: doc.revision for doc in list_indexed_documents(db, ids)}
    if not current:
        return "failed", None, "No searchable PDFs remain. Review the Library and resubmit."
    changed = [doc["filename"] for doc in job["scope"]
               if current.get(doc["document_id"]) != doc["revision"]]
    if changed:
        return "failed", None, "Source changed or unavailable. Review and resubmit: " + ", ".join(changed)
    if not hits:
        return "no_matches", None, None
    return "completed", render(job, hits), None


def process_next(db: Connection) -> bool:
    with db.transaction(), db.cursor(row_factory=dict_row) as cursor:
        cursor.execute("""
            SELECT * FROM research_reports WHERE status = 'queued'
            ORDER BY created_at, id LIMIT 1 FOR UPDATE SKIP LOCKED
        """)
        job = cursor.fetchone()
        if job is None:
            return False
        try:
            # A savepoint keeps the queue row writable after a failed search.
            with db.transaction():
                status, markdown, diagnostic = generate(db, cursor, job)
        except Exception as exc:
            logger.error("Report processing failed request_id=%s error=%s",
                         job["request_id"], type(exc).__name__)
            status, markdown = "failed", None
            diagnostic = "Report processing failed. Retry or check worker logs with the request ID."
        cursor.execute(
            "UPDATE research_reports SET status = %s, markdown = %s, diagnostic = %s WHERE id = %s",
            (status, markdown, diagnostic, job["id"]),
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
