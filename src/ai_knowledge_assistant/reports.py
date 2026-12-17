from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, HTTPException, Request, Response
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, StringConstraints, field_validator

from .keywords import terms
from .manifest import configuration, fingerprint, normalized_terms
from .relevance import THRESHOLDS
from .storage import connect_database, list_indexed_documents

router = APIRouter(prefix="/reports")


class ResearchRequest(BaseModel):
    language: Literal["auto", "en", "es"] = "auto"
    mode: Literal["strict", "balanced", "broad"] = "balanced"
    keyword: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    document_revisions: dict[Annotated[int, Field(gt=0, le=2**63 - 1)], str] = Field(min_length=1)

    @field_validator("keyword")
    @classmethod
    def normalize_keywords(cls, value: str) -> str:
        labels = terms(value)
        if not labels:
            raise ValueError("Enter at least one keyword or phrase.")
        return ", ".join(labels)


def replay(cursor, key, body):
    cursor.execute("""
        SELECT id, request_id, created_at, keyword, version, status, stage, completed_count, total_count, mode, thresholds, language, scope
        FROM research_reports WHERE submission_key = %s
    """, (key,))
    job = cursor.fetchone()
    if job:
        revisions = {doc["document_id"]: doc["revision"] for doc in job.pop("scope")}
        if (normalized_terms(job["keyword"]) != normalized_terms(body.keyword)
                or revisions != body.document_revisions
                or (job["language"] or "auto") != body.language
                or (job["mode"] or "balanced") != body.mode):
            raise HTTPException(409, "This submission key already belongs to a different request.")
    return job


def confirmed(db, cursor, body):
    documents = list_indexed_documents(db, list(body.document_revisions))
    if {doc.document_id: doc.revision for doc in documents} != body.document_revisions:
        raise HTTPException(409, "PDFs changed or are unavailable. Review the Library and confirm again.")
    cursor.execute("SELECT id, content_sha256 FROM documents WHERE id = ANY(%s::bigint[])",
                   (list(body.document_revisions),))
    hashes = {doc["id"]: doc["content_sha256"] for doc in cursor}
    scope = [
        {"document_id": doc.document_id, "filename": doc.filename, "revision": doc.revision,
         "content_sha256": hashes[doc.document_id]}
        for doc in documents
    ]
    return configuration(body.keyword, body.language, body.mode, scope)


def latest(cursor, digest):
    cursor.execute("""
        SELECT id, created_at, version, status FROM research_reports
        WHERE fingerprint = %s AND status = 'completed'
        ORDER BY version DESC LIMIT 1
    """, (digest,))
    return cursor.fetchone()


@router.post("/lookup")
def lookup(body: ResearchRequest):
    with connect_database() as db, db.cursor(row_factory=dict_row) as cursor:
        return {"existing": latest(cursor, fingerprint(confirmed(db, cursor, body)))}


@router.post("", status_code=202)
def submit(body: ResearchRequest, request: Request, response: Response,
           idempotency_key: UUID | None = Header(None),
           report_policy: Literal["offer", "fresh"] = Header("fresh")):
    with connect_database() as db, db.transaction(), db.cursor(row_factory=dict_row) as cursor:
        if idempotency_key and (existing := replay(cursor, idempotency_key, body)):
            return existing
        config = confirmed(db, cursor, body)
        scope = config["scope"]
        digest = fingerprint(config)
        # Serialize version assignment for equivalent submissions only.
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (digest,))
        if idempotency_key and (existing := replay(cursor, idempotency_key, body)):
            return existing
        if report_policy == "offer" and (match := latest(cursor, digest)):
            response.status_code = 200
            return {"existing": match}
        cursor.execute("SELECT COALESCE(MAX(version), 0) + 1 AS next FROM research_reports WHERE fingerprint = %s",
                       (digest,))
        version = cursor.fetchone()["next"]
        cursor.execute(
            """
            INSERT INTO research_reports
                (id, request_id, keyword, scope, submission_key, stage, completed_count, total_count, mode, thresholds, language, manifest, fingerprint, version)
            VALUES (%s, %s, %s, %s, %s, 'Queued', 0, 3, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (submission_key) DO NOTHING
            RETURNING id, request_id, created_at, keyword, version, status, stage, completed_count, total_count, mode, thresholds, language
            """,
            (uuid4(), request.state.request_id, body.keyword, Jsonb(scope), idempotency_key,
             body.mode, Jsonb(THRESHOLDS[body.mode]), body.language, Jsonb(config), digest, version),
        )
        return cursor.fetchone() or replay(cursor, idempotency_key, body)


@router.get("")
def history():
    with connect_database() as db, db.cursor(row_factory=dict_row) as cursor:
        cursor.execute("""
            SELECT id, request_id, created_at, keyword, version, status, stage, completed_count, total_count, mode, thresholds, language
            FROM research_reports ORDER BY created_at DESC, id DESC
        """)
        return cursor.fetchall()


@router.get("/{report_id}")
def detail(report_id: UUID):
    with connect_database() as db, db.cursor(row_factory=dict_row) as cursor:
        cursor.execute("""
            SELECT id, request_id, created_at, keyword, scope, status, markdown, diagnostic,
                   stage, completed_count, total_count, mode, thresholds, language, report_language,
                   manifest, evidence, version, fingerprint, attempt, cancel_requested, candidate_count, decision, projection, usage, judgments
            FROM research_reports WHERE id = %s
        """, (report_id,))
        report = cursor.fetchone()
        if report is None:
            raise HTTPException(404, "Report not found.")
        return report


@router.post("/{report_id}/retry", status_code=202)
def retry(report_id: UUID, attempt: int):
    with connect_database() as db, db.cursor(row_factory=dict_row) as cursor:
        cursor.execute("""
            UPDATE research_reports SET status = 'queued', stage = 'Queued',
                attempt = attempt + 1, cancel_requested = false, diagnostic = NULL
            WHERE id = %s AND attempt = %s AND status IN ('failed', 'partial', 'cancelled')
              AND decision IS DISTINCT FROM 'cancelled'
            RETURNING id, status, attempt
        """, (report_id, attempt))
        if row := cursor.fetchone():
            return row
        cursor.execute("SELECT id, status, attempt FROM research_reports WHERE id = %s", (report_id,))
        row = cursor.fetchone()
        if not row:
            raise HTTPException(404, "Report not found.")
        if row["attempt"] <= attempt:
            raise HTTPException(409, "This report cannot be retried.")
        return row


@router.post("/{report_id}/{action}")
def decide(report_id: UUID, action: Literal["approve", "cancel"], attempt: int | None = None):
    approved = action == "approve"
    decision = "approved" if approved else "cancelled"
    with connect_database() as db, db.cursor(row_factory=dict_row) as cursor:
        if not approved:
            cursor.execute("""
                UPDATE research_reports SET cancel_requested = true,
                    diagnostic = CASE WHEN status = 'queued' THEN
                        'Cancelled while queued. Retry unfinished work. Request ID: ' || request_id
                        ELSE diagnostic END,
                    status = CASE WHEN status = 'queued' THEN 'cancelled' ELSE status END
                WHERE id = %s AND status IN ('queued', 'running', 'cancelled')
                  AND (attempt = %s OR (%s::integer IS NULL AND attempt = 0 AND decision IS NULL))
                RETURNING id, status, decision
            """, (report_id, attempt, attempt))
            if saved := cursor.fetchone():
                return saved
        cursor.execute("""
            UPDATE research_reports
            SET decision = %s, status = %s, stage = %s,
                checkpoint = CASE WHEN %s THEN checkpoint END
            WHERE id = %s AND status = 'awaiting_approval'
              AND decision IS NULL AND checkpoint IS NOT NULL AND %s::integer IS NULL
            RETURNING id, status, decision
        """, (decision, "queued" if approved else "cancelled",
              "Approved" if approved else "Cancelled", approved, report_id, attempt))
        if saved := cursor.fetchone():
            return saved
        cursor.execute("SELECT id, status, decision FROM research_reports WHERE id = %s", (report_id,))
        existing = cursor.fetchone()
        if existing is None:
            raise HTTPException(404, "Report not found.")
        if existing["decision"] != decision:
            raise HTTPException(409, "This report is no longer waiting for that decision.")
        return existing
