"""Persist the exact index scope and rendering settings used for each report."""

import hashlib
import json
import re
from typing import Literal

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, PositiveInt, field_validator

RULES_VERSION = "research-v1"


class ScopeError(ValueError):
    """The selected library scope is no longer available."""


class ReportRequest(BaseModel):
    keywords: str = Field(max_length=2000)
    document_ids: list[PositiveInt] = Field(default_factory=list)
    language: Literal["auto", "en", "es"] = "auto"
    precision: Literal["strict", "balanced", "broad"] = "balanced"
    force: bool = False

    @field_validator("keywords")
    @classmethod
    def validate_keywords(cls, value):
        if not split_keywords(value):
            raise ValueError("Enter at least one keyword.")
        return value


def split_keywords(value: str) -> list[str]:
    terms = {}
    for part in re.split(r"[,，\r\n]+", value):
        term = " ".join(part.split())
        if term:
            terms.setdefault(term.casefold(), term)
    return list(terms.values())


def document_scope(db: Connection, ids: list[int]) -> list[dict]:
    with db.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT d.id, d.filename, d.content_sha256 AS digest,
                   max(c.id) AS last_chunk, count(*) AS chunk_count
            FROM documents d JOIN document_chunks c ON c.document_id = d.id
            WHERE %s OR d.id = ANY(%s)
            GROUP BY d.id ORDER BY d.id
            """,
            (not ids, ids),
        )
        documents = cursor.fetchall()
    if not documents or (ids and len(documents) != len(set(ids))):
        raise ScopeError("Review your PDF selection. One or more documents are unavailable.")
    return documents


def create_report(db: Connection, request: ReportRequest, request_id: str) -> dict:
    documents = document_scope(db, request.document_ids)
    terms = split_keywords(request.keywords)
    identity = [RULES_VERSION, sorted(term.casefold() for term in terms), documents,
                request.language, request.precision]
    fingerprint = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    with db.cursor(row_factory=dict_row) as cursor:
        if not request.force:
            cursor.execute(
                """SELECT id, created_at FROM research_reports
                   WHERE fingerprint = %s AND status = 'completed'
                   ORDER BY created_at DESC LIMIT 1""", (fingerprint,),
            )
            previous = cursor.fetchone()
            if previous:
                return {**previous, "status": "reusable"}
        cursor.execute(
            """INSERT INTO research_reports
               (request_id, fingerprint, keywords, documents, language, precision_mode)
               VALUES (%s, %s, %s, %s, %s, %s) RETURNING id, status, created_at""",
            (request_id, fingerprint, Jsonb(terms), Jsonb(documents),
             request.language, request.precision),
        )
        return cursor.fetchone()


def get_report(db: Connection, report_id) -> dict | None:
    with db.cursor(row_factory=dict_row) as cursor:
        cursor.execute("SELECT * FROM research_reports WHERE id = %s", (report_id,))
        return cursor.fetchone()
