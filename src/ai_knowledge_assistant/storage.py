from psycopg import Connection

def save_document_index(
    connection: Connection,
    *,
    filename: str,
    size_bytes: int,
    content_sha256: str,
    chunks: list[tuple[int, str, list[float]]],
) -> int:
    with connection.transaction():
        row = connection.execute(
            """
            INSERT INTO documents (filename, size_bytes, content_sha256)
            VALUES (%s, %s, %s)
            ON CONFLICT (content_sha256) DO NOTHING
            RETURNING id
            """,
            (filename, size_bytes, content_sha256),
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
        chunk_rows = [
            (document_id, page_number, chunk_index, text, embedding)
            for chunk_index, (page_number, text, embedding) in enumerate(chunks)
        ]

        with connection.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO document_chunks
                    (document_id, page_number, chunk_index, content, embedding)
                VALUES (%s, %s, %s, %s, %s::vector)
                """,
                chunk_rows,
            )

    return document_id
