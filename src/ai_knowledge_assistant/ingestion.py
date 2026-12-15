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
    page_outcomes: list[str] | None = None,
    chunk_starts: list[int] | None = None,
) -> int:
    content_hash = sha256(pdf_bytes).hexdigest()

    with connect_database() as connection:
        existing = connection.execute(
            "SELECT id, ocr_indexed, page_outcomes FROM documents WHERE content_sha256 = %s",
            (content_hash,),
        ).fetchone()

        if existing is not None:
            document_id, has_ocr, previous = existing
            upgrading = bool(ocr_pages) and not has_ocr
            restoring = (
                page_outcomes is not None and (not has_ocr or bool(ocr_pages))
                and (previous is None or (
                    "extraction_failed" in previous and "extraction_failed" not in page_outcomes
                ))
            )
            if not upgrading and not restoring:
                return document_id
        
        embedder = create_embedder()

        return save_document_index(
            connection,
            filename=filename,
            size_bytes=len(pdf_bytes),
            content_sha256=content_hash,
            chunks=embed_pdf_chunks(chunks, embedder),
            ocr_pages=ocr_pages,
            page_outcomes=page_outcomes,
            chunk_starts=chunk_starts,
        )
