from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, StringConstraints, field_validator

from .keywords import terms
from .storage import connect_database, list_indexed_documents

router = APIRouter(prefix="/reports")


class ResearchRequest(BaseModel):
    keyword: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    document_revisions: dict[Annotated[int, Field(gt=0, le=2**63 - 1)], str] = Field(min_length=1)

    @field_validator("keyword")
    @classmethod
    def normalize_keywords(cls, value: str) -> str:
        labels = terms(value)
        if not labels:
            raise ValueError("Enter at least one keyword or phrase.")
        return ", ".join(labels)


@router.post("", status_code=202)
def submit(body: ResearchRequest, request: Request):
    with connect_database() as db, db.cursor(row_factory=dict_row) as cursor:
        documents = list_indexed_documents(db, list(body.document_revisions))
        if {doc.document_id: doc.revision for doc in documents} != body.document_revisions:
            raise HTTPException(409, "PDFs changed or are unavailable. Review the Library and confirm again.")
        scope = [
            {"document_id": doc.document_id, "filename": doc.filename, "revision": doc.revision}
            for doc in documents
        ]
        cursor.execute(
            """
            INSERT INTO research_reports (id, request_id, keyword, scope)
            VALUES (%s, %s, %s, %s)
            RETURNING id, request_id, created_at, keyword, status
            """,
            (uuid4(), request.state.request_id, body.keyword, Jsonb(scope)),
        )
        return cursor.fetchone()


@router.get("")
def history():
    with connect_database() as db, db.cursor(row_factory=dict_row) as cursor:
        cursor.execute("""
            SELECT id, request_id, created_at, keyword, status
            FROM research_reports ORDER BY created_at DESC, id DESC
        """)
        return cursor.fetchall()


@router.get("/{report_id}")
def detail(report_id: UUID):
    with connect_database() as db, db.cursor(row_factory=dict_row) as cursor:
        cursor.execute("SELECT * FROM research_reports WHERE id = %s", (report_id,))
        report = cursor.fetchone()
        if report is None:
            raise HTTPException(404, "Report not found.")
        return report
