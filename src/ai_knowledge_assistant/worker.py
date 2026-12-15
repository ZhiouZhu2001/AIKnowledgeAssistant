"""Run one keyword research job at a time outside the API process."""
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
    if any(hit["reason"] != "Literal match" for hit in hits):
        lines.append("Related results may include allowances or spending limits. "
                     "Check the original wording before treating an amount as a price.")
    for hit in hits:
        doc_id = hit["document_id"]
        origin = " · OCR" if hit["source"] == "ocr" else ""
        match = hit["reason"]
        lines.extend([
            f"### PDF #{doc_id} · Page {hit['page_number']}{origin} · {match}",
            quoted(names[doc_id] + "\n" + hit["content"]),
        ])
    return "\n\n".join(lines)


# Only fixed patterns reach PostgreSQL. User text remains a literal substring.
PRICE_TERMS = (
    "price", "prices", "pricing", "cost", "costs", "fee", "fees", "fare", "fares",
    "precio", "precios", "coste", "costes", "costo", "costos", "tarifa", "tarifas",
)
PRICING = r"\m(" + "|".join(PRICE_TERMS) + r")\M"
AMOUNT = (
    r"(?:[$€£]|\m(?:eur|usd|gbp))\s*[0-9]"
    r"|[0-9]\s*(?:[$€£]|(?:eur|usd|gbp|euros?|dollars?|dólares?|libras? esterlinas?)\M)"
)


def price_context(keyword: str) -> str | None:
    """Return the required subject, an empty string for all prices, or None for literal only."""
    words = keyword.casefold().split()
    if words[-1] in PRICE_TERMS:
        return " ".join(words[:-1])
    if words[0] in PRICE_TERMS:
        rest = words[1:]
        if rest and rest[0] in {"of", "for", "del", "de"}:
            rest = rest[1:]
            if rest and rest[0] in {"la", "el", "los", "las"}:
                rest = rest[1:]
        return " ".join(rest) or None
    return None


def search(cursor, job):
    ids = [doc["document_id"] for doc in job["scope"]]
    subject = price_context(job["keyword"])
    cursor.execute(
        """
        WITH candidates AS (
            SELECT document_id, page_number, chunk_index, source, content,
                CASE
                    WHEN strpos(lower(content), lower(%(keyword)s)) > 0 THEN 'Literal match'
                    WHEN strpos(lower(content), %(subject)s::text) > 0 THEN
                        CASE
                            WHEN content ~* %(amount)s THEN 'Related amount'
                            WHEN content ~* %(pricing)s THEN 'Related pricing term'
                        END
                END AS reason
            FROM document_chunks
            WHERE document_id = ANY(%(ids)s::bigint[])
        )
        SELECT * FROM candidates WHERE reason IS NOT NULL
        ORDER BY (reason = 'Literal match') DESC, document_id, page_number, chunk_index
        """,
        {"ids": ids, "keyword": job["keyword"], "subject": subject,
         "amount": AMOUNT, "pricing": PRICING},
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
