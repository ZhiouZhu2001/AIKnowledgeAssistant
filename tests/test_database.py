import os
import psycopg
import pytest

from contextlib import nullcontext
from hashlib import sha256
from collections.abc import Iterator
from langchain_core.embeddings import Embeddings

from ai_knowledge_assistant import ingestion
from ai_knowledge_assistant.storage import save_document_index, search_chunks
from ai_knowledge_assistant.retrieval import retrieve_chunks

@pytest.fixture
def db_connection(pytestconfig: pytest.Config) -> Iterator[psycopg.Connection]:
    if not pytestconfig.getoption("--db-integration"):
        pytest.skip("Use --db-integration to run PostgresSQL tests")

    password = os.getenv("KNOWLEDGE_TEST_DB_PASSWORD") 
    if not password:
        pytest.fail("Set KNOWLEDGE_TEST_DB_PASSWORD in .env")

    with psycopg.connect(
        host="127.0.0.1",
        port=5434,
        dbname="ai_knowledge_assistant_test",
        user="test_user",
        password=password,
        connect_timeout=5,
    ) as connection:
        yield connection


def test_test_database_accepts_vector_parameter(
    db_connection: psycopg.Connection,
) -> None:
    embedding = [1.0] + [0.0] * 1535
    result = db_connection.execute(
        "SELECT current_database(), vector_dims(%s::vector)",
        (embedding,),
    ).fetchone()

    assert result == ("ai_knowledge_assistant_test", 1536)


def test_save_document_index_preserves_source_pages(
    db_connection: psycopg.Connection,
) -> None:
    payload = b"day5-index-test"
    embedding = [1.0] + [0.0] * 1535

    with db_connection.transaction(force_rollback=True):
        document_id = save_document_index(
            db_connection,
            filename = "travel.pdf",
            size_bytes = len(payload),
            content_sha256 = sha256(payload).hexdigest(),
            chunks = [
                (1, "Hotel allowance", embedding),
                (3, "Breakfast is included", embedding),
            ],
        )

        rows = db_connection.execute(
            """
                SELECT d.filename, c.page_number, c.chunk_index, c.content, vector_dims(c.embedding)
                FROM documents as d
                JOIN document_chunks AS c ON c.document_id = d.id
                WHERE d.id = %s
                ORDER BY c.chunk_index
            """,
            (document_id,),
        ).fetchall()

    assert rows == [
        ("travel.pdf", 1, 0, "Hotel allowance", 1536),
        ("travel.pdf", 3, 1, "Breakfast is included", 1536),
    ]

def test_save_document_index_rolls_back_failed_chunk(
    db_connection: psycopg.Connection,
) -> None:
    payload = b"day5-rollback-test"
    content_hash = sha256(payload).hexdigest()
    first_text = "Day 5 rollback test first chunk"
    embedding = [1.0] + [0.0] * 1535

    with db_connection.transaction(force_rollback=True):
        with pytest.raises(
            psycopg.errors.DataException,
            match="expected 1536 dimensions, not 2",
        ):
            save_document_index(
                db_connection,
                filename="rollback.pdf",
                size_bytes=len(payload),
                content_sha256=content_hash,
                chunks=[
                    (1, first_text, embedding),
                    (3, "Breakfast is included", [1.0, 0.0]),
                ],
            )
        
        counts = db_connection.execute(
            """
            SELECT 
                (SELECT count(*) FROM documents WHERE content_sha256 = %s),
                (SELECT count(*) FROM document_chunks WHERE content = %s)
            """,
            (content_hash, first_text)
        ).fetchone()

        assert counts == (0,0)

        document_id = save_document_index(
            db_connection,
            filename="rollback.pdf",
            size_bytes=len(payload),
            content_sha256=content_hash,
            chunks=[
                (1, first_text, embedding),
                (3, "Breakfast is included", embedding),
            ],
        )
        pages = db_connection.execute(
            """
            SELECT page_number
            FROM document_chunks
            WHERE document_id = %s
            ORDER BY chunk_index
            """,
            (document_id,),
        ).fetchall()

        assert pages == [(1,), (3,)]

def test_save_document_index_reuses_same_content(
    db_connection: psycopg.Connection
) -> None:
    payload = b"day5-dedup-test"
    content_hash = sha256(payload).hexdigest()
    embedding = [1.0] + [0.0] * 1535

    with db_connection.transaction(force_rollback=True):
        first_id = save_document_index(
            db_connection,
            filename="travel.pdf",
            size_bytes=len(payload),
            content_sha256=content_hash,
            chunks=[(1, "Original text", embedding)],
        )
        duplicate_id = save_document_index(
            db_connection,
            filename="travel-copy.pdf",
            size_bytes=len(payload),
            content_sha256=content_hash,
            chunks=[(1, "Replacement text", embedding)],
        )
        rows = db_connection.execute(
            """
            SELECT d.filename, c.content
            FROM documents AS d
            JOIN document_chunks AS c ON c.document_id = d.id
            WHERE d.content_sha256 = %s
            """,
            (content_hash,),
        ).fetchall()

        assert duplicate_id == first_id
        assert rows == [("travel.pdf", "Original text")]


def test_save_document_index_keeps_distinct_content_with_same_filename(
    db_connection: psycopg.Connection,
) -> None:
    embedding = [1.0] + [0.0] * 1535
    document_ids = []
    
    with db_connection.transaction(force_rollback=True):
        for text in ("Hotel allowance","Meal allowance"):
            payload = text.encode("utf-8")
            document_id = save_document_index(
                db_connection,
                filename="policy.pdf",
                size_bytes=len(payload),
                content_sha256=sha256(payload).hexdigest(),
                chunks=[(1, text, embedding)],
            )
            document_ids.append(document_id)

        assert document_ids[0] != document_ids[1]


def test_search_chunks_ranks_hits_across_documents(
    db_connection: psycopg.Connection,
) -> None:
    padding = [0.0] * 1534
    query = padding + [1.0, 0.0]
    related = padding + [0.8, 0.6]
    unrelated = padding + [0.0, 1.0]

    question = "What does the travel policy say about hotels and breakfast?"

    class FixedQueryEmbeddings(Embeddings):
        def embed_documents(self, texts: list[str]) -> list[list[float]]:
            raise AssertionError("Retrieval should call embed_query")

        def embed_query(self, text:str) -> list[float]:
            assert text == question
            return query

    with db_connection.transaction(force_rollback=True):
        travel_id = save_document_index(
            db_connection,
            filename="travel.pdf",
            size_bytes=100,
            content_sha256=sha256(b"day6-travel").hexdigest(),
            chunks=[
                (1, "Hotel allowance", query),
                (2, "Office printer setup", unrelated),
            ],
        )

        meals_id = save_document_index(
            db_connection,
            filename="meals.pdf",
            size_bytes=100,
            content_sha256=sha256(b"day6-meals").hexdigest(),
            chunks=[(3, "Breakfast is included", related)],
        )

        hits = retrieve_chunks(
            db_connection, question, FixedQueryEmbeddings(), top_k=2
        )

    assert [(hit.document_id, hit.filename, hit.page_number) for hit in hits] == [
        (travel_id, "travel.pdf",1),
        (meals_id, "meals.pdf", 3),
    ]
    assert [hit.score for hit in hits] == pytest.approx([1.0, 0.8])

def test_ocr_upgrade_keeps_old_index_on_failure(db_connection, monkeypatch) -> None:
    embedding = [1.0] + [0.0] * 1535
    original = [(1, "Original text")]
    ocr_text = "Recognized text"
    upgraded = [*original, (4, ocr_text)]
    payload = b"day11-ocr-upgrade-test"
    break_ocr = False
    
    class FixedEmbeddings(Embeddings):
        def embed_documents(self, texts: list[str]) -> list[list[float]]:
            return [
                [1.0, 0.0] if break_ocr and text == ocr_text else embedding
                for text in texts
            ]

        def embed_query(self, text: str) -> list[float]:
            raise AssertionError("This test supplies lits own query vector")

    monkeypatch.setattr(ingestion, "connect_database", lambda: nullcontext(db_connection))
    monkeypatch.setattr(ingestion, "create_embedder", FixedEmbeddings)

    with db_connection.transaction(force_rollback=True):
        document_id = ingestion.index_document("mixed.pdf", payload, original)

        break_ocr = True
        with pytest.raises(psycopg.errors.DataException, match="expected 1536 dimensions"):
            ingestion.index_document("mixed.pdf", payload, upgraded, ocr_pages={4})

        hits = search_chunks(db_connection, embedding, top_k=10)
        assert [(hit.page_number, hit.content) for hit in hits
        if hit.document_id == document_id] == [(1, "Original text")]

        break_ocr = False
        assert ingestion.index_document(
            "mixed.pdf", payload, upgraded, ocr_pages={4}
        ) == document_id

        rows = db_connection.execute(
            """
            SELECT c.page_number, c.source, d.ocr_indexed
            FROM document_chunks AS c
            JOIN documents AS d ON d.id = c.document_id
            WHERE d.id = %s
            ORDER BY c.chunk_index
            """,
            (document_id,),
        ).fetchall()

        assert rows == [(1, "text", True), (4,"ocr",True)]