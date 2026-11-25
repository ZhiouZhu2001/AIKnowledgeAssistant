import os
from hashlib import sha256

from langchain_openai import OpenAIEmbeddings
from psycopg import connect

from .embeddings import embed_pdf_chunks
from .storage import save_document_index

def index_document(
    filename: str,
    pdf_bytes: bytes,
    chunks: list[tuple[int, str]],
) -> int:
    content_hash = sha256(pdf_bytes).hexdigest()

    with connect(
        host=os.getenv("KNOWLEDGE_DB_HOST","127.0.0.1"),
        port=os.getenv("KNOWLEDGE_DB_PORT", "5433"),
        dbname="ai_knowledge_assistant",
        user="postgres",
        password=os.environ["KNOWLEDGE_DB_PASSWORD"],
        connect_timeout=5,
        autocommit=True,
    ) as connection:
        existing = connection.execute(
            "SELECT id FROM documents WHERE content_sha256 = %s",
            (content_hash,),
        ).fetchone()

        if existing is not None:
            return existing[0]
        
        embedder = OpenAIEmbeddings(
            model="text-embedding-3-small",
            request_timeout=15,
            max_retries=0,
        )

        return save_document_index(
            connection,
            filename=filename,
            size_bytes=len(pdf_bytes),
            content_sha256=content_hash,
            chunks=embed_pdf_chunks(chunks, embedder)
        )
