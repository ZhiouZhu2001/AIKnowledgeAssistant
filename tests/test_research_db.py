import os
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql

from ai_knowledge_assistant.storage import save_document_index


@pytest.fixture
def research_db(pytestconfig):
    if not pytestconfig.getoption("--db-integration"):
        pytest.skip("Requires the isolated test database")
    schema = sql.Identifier("research_" + uuid4().hex)
    with psycopg.connect(
        host="127.0.0.1", port=5434, dbname="ai_knowledge_assistant_test",
        user="test_user", password=os.environ["KNOWLEDGE_TEST_DB_PASSWORD"],
        autocommit=True,
    ) as db:
        db.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        try:
            db.execute(sql.SQL("SET search_path TO {}, public").format(schema))
            for migration in sorted(Path("sql").glob("*.sql")):
                db.execute(migration.read_text(encoding="utf-8-sig"))
            yield db
        finally:
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))


def index(db, name, text, page=1):
    return save_document_index(
        db, filename=name, content_sha256=name, size_bytes=100,
        chunks=[(page, text, [1.0] + [0.0] * 1535)],
    )


def test_report_records_capture_scope_and_reject_missing_documents(research_db):
    from ai_knowledge_assistant.reports import ReportRequest, create_report, get_report, ScopeError

    selected = index(research_db, "Selected.pdf", "Train ticket")
    index(research_db, "Other.pdf", "Unrelated")
    request = ReportRequest(keywords="Train ticket, train ticket\nRail", document_ids=[selected])
    report = create_report(research_db, request, "request-1")
    stored = get_report(research_db, report["id"])
    assert stored["status"] == "queued"
    assert stored["keywords"] == ["Train ticket", "Rail"]
    assert [doc["filename"] for doc in stored["documents"]] == ["Selected.pdf"]
    with pytest.raises(ScopeError):
        create_report(research_db, ReportRequest(keywords="Rail", document_ids=[999]), "request-2")
