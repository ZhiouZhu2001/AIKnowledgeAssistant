import os
from collections.abc import Collection

from psycopg import Connection, connect
from psycopg.rows import class_row
from dataclasses import dataclass

def connect_database() -> Connection:
    return connect(
        host=os.getenv("KNOWLEDGE_DB_HOST", "127.0.0.1"),
        port=os.getenv("KNOWLEDGE_DB_PORT", "5433"),
        dbname=os.getenv("KNOWLEDGE_DB_NAME", "ai_knowledge_assistant"),
        user=os.getenv("KNOWLEDGE_DB_USER", "postgres"),
        password=os.environ["KNOWLEDGE_DB_PASSWORD"],
        connect_timeout=5,
        autocommit=True,
    )

def save_document_index(
    connection: Connection,
    *,
    filename: str,
    size_bytes: int,
    content_sha256: str,
    chunks: list[tuple[int, str, list[float]]],
    ocr_pages: Collection[int] = (),
) -> int:
    ocr_indexed = any(page in ocr_pages for page, _, _ in chunks)

    with connection.transaction():
        row = connection.execute(
            """
            INSERT INTO documents (filename, size_bytes, content_sha256, ocr_indexed)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (content_sha256) DO UPDATE
                SET ocr_indexed = TRUE
                WHERE EXCLUDED.ocr_indexed AND NOT documents.ocr_indexed
            RETURNING id
            """,
            (filename, size_bytes, content_sha256, ocr_indexed),
        ).fetchone()
        if row is None:
            existing = connection.execute(
                "SELECT id FROM documents WHERE content_sha256 = %s",
                (content_sha256,),
            ).fetchone()
            if existing is None:
                raise RuntimeError("Could not find the existing document")
            return existing[0]

        document_id = row[0]

        if ocr_indexed:
            connection.execute(
                "DELETE FROM document_chunks WHERE document_id = %s",
                (document_id,),
            )

        chunk_rows = [
            (
                document_id, page_number, chunk_index, text, embedding,
                "ocr" if page_number in ocr_pages else "text",
            )
            for chunk_index, (page_number, text, embedding) in enumerate(chunks)
        ]

        with connection.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO document_chunks
                    (document_id, page_number, chunk_index, content, embedding, source)
                VALUES (%s, %s, %s, %s, %s::vector, %s)
                """,
                chunk_rows,
            )

    return document_id


@dataclass(frozen=True)
class SearchHit:
    chunk_id: int
    document_id: int
    filename: str
    page_number: int
    content: str
    score: float

def search_chunks(
    connection: Connection,
    query_embedding: list[float],
    *,
    top_k: int,
    document_ids: list[int] | None = None,
) -> list[SearchHit]:
    with connection.cursor(row_factory=class_row(SearchHit)) as cursor:
        cursor.execute(
            """
            SELECT c.id AS chunk_id, c.document_id, d.filename,
                    c.page_number, c.content,
                    1 - (c.embedding <=> %s::vector) AS score
            FROM document_chunks AS c
            JOIN documents AS d ON d.id = c.document_id
            WHERE (%s::bigint[] IS NULL OR c.document_id = ANY(%s::bigint[]))
            ORDER BY score DESC, c.id ASC
            LIMIT %s
            """,
            (query_embedding, document_ids, document_ids, top_k),
        )
        return cursor.fetchall()

@dataclass(frozen=True)
class IndexedDocument:
    document_id: int
    filename: str
    revision: str


class StaleSelectionError(ValueError):
    def __init__(self, document_ids: list[int]):
        self.document_ids = document_ids
        super().__init__("The PDF selection needs review.")


def list_indexed_documents(
    connection: Connection, document_ids: list[int] | None = None
) -> list[IndexedDocument]:
    with connection.cursor(row_factory=class_row(IndexedDocument)) as cursor:
        cursor.execute(
            """
            SELECT d.id AS document_id, d.filename,
                   md5(json_build_array(d.content_sha256, d.filename,
                                        d.ocr_indexed, first_chunk.id)::text) AS revision
            FROM documents AS d
            JOIN LATERAL (
                SELECT id FROM document_chunks
                WHERE document_id = d.id ORDER BY chunk_index LIMIT 1
            ) AS first_chunk ON TRUE
            WHERE (%s::bigint[] IS NULL OR d.id = ANY(%s::bigint[]))
            ORDER BY d.id DESC
            """,
            (document_ids, document_ids),
        )
        return cursor.fetchall()
