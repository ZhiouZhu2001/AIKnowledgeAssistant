"""Run one keyword research job at a time outside the API process."""
import logging
from time import sleep

from psycopg import Connection, OperationalError
from psycopg.rows import dict_row

from .keywords import terms
from .passages import passages
from .report_coverage import coverage_lines
from .storage import connect_database, list_indexed_documents

logger = logging.getLogger(__name__)


def quoted(text: str) -> str:
    # Indented Markdown code blocks keep PDF content and filenames inert.
    return "\n".join("    " + line for line in text.split("\n"))


def render(job, hits, coverage):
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

    lines.append(f"## Matching excerpts ({len(hits)})")
    if any(reason != "Literal match" for hit in hits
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
            quoted(names[doc_id] + "\n" + hit["content"]),
        ])
    return "\n\n".join(lines)


def search(cursor, job):
    ids = [doc["document_id"] for doc in job["scope"]]
    with cursor.connection.cursor(name="research_chunks", row_factory=dict_row) as chunks:
        chunks.execute("""
            SELECT document_id, page_number, chunk_index, source, content, start_char
            FROM document_chunks
            WHERE document_id = ANY(%s::bigint[])
            ORDER BY document_id, chunk_index
        """, (ids,))
        searched = {doc_id: set() for doc_id in ids}

        def track_pages():
            for chunk in chunks:
                if not chunk["content"].strip():
                    continue
                searched[chunk["document_id"]].add(chunk["page_number"])
                yield chunk

        hits = passages(track_pages(), terms(job["keyword"]))
        return hits, searched


def generate(db, cursor, job):
    hits, searched = search(cursor, job)
    # Revalidate after reading evidence so a concurrent reindex cannot slip through.
    ids = [doc["document_id"] for doc in job["scope"]]
    documents = list_indexed_documents(db, ids)
    current = {doc.document_id: doc.revision for doc in documents}
    if not current:
        return "failed", None, "No searchable PDFs remain. Review the Library and resubmit."
    changed = [doc["filename"] for doc in job["scope"]
               if current.get(doc["document_id"]) != doc["revision"]]
    if changed:
        return "failed", None, "Source changed or unavailable. Review and resubmit: " + ", ".join(changed)
    if not any(searched.values()):
        return "failed", None, "No searchable text in the confirmed PDFs. Reindex them and retry."
    coverage = coverage_lines(documents, searched)
    if not hits:
        count = sum(map(len, searched.values()))
        pages = "page" if count == 1 else "pages"
        message = f"No matches in the {count} {pages} searched. This result excludes any unsearched pages."
        return "no_matches", None, "\n\n".join([message, *coverage])
    return "completed", render(job, hits, coverage), None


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
