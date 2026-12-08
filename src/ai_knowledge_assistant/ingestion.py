from hashlib import sha256
from collections.abc import Collection

from .embeddings import embed_pdf_chunks, create_embedder
from .storage import connect_database, save_document_index

def index_document(
    filename: str,
    pdf_bytes: bytes,
    chunks: list[tuple[int, str]],
    *,
    ocr_pages: Collection[int] = (),
) -> int:
    content_hash = sha256(pdf_bytes).hexdigest()

    with connect_database() as connection:
        existing = connection.execute(
            "SELECT id, ocr_indexed FROM documents WHERE content_sha256 = %s",
            (content_hash,),
        ).fetchone()

        if existing is not None and (existing[1] or not ocr_pages):
            return existing[0]
        
        embedder = create_embedder()

        return save_document_index(
            connection,
            filename=filename,
            size_bytes=len(pdf_bytes),
            content_sha256=content_hash,
            chunks=embed_pdf_chunks(chunks, embedder),
            ocr_pages = ocr_pages
        )
