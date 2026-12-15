import os
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from ai_knowledge_assistant.ingestion import index_document
from ai_knowledge_assistant.main import inspect_pdf
from ai_knowledge_assistant.storage import connect_database

def configure_eval_db() -> None:
    os.environ.update(
        KNOWLEDGE_DB_HOST="127.0.0.1",
        KNOWLEDGE_DB_PORT="5435",
        KNOWLEDGE_DB_NAME="ai_knowledge_assistant_eval",
        KNOWLEDGE_DB_USER="eval_user",
        KNOWLEDGE_DB_PASSWORD=os.environ["KNOWLEDGE_EVAL_DB_PASSWORD"],
        LANGSMITH_TRACING="false",
    )

def main() -> None:

    configure_eval_db()

    paths = [
        Path("tests/fixtures/test-sample.pdf"),
        Path("tests/fixtures/receipts-sample.pdf"),
        Path("evaluation/travel-rules-sample.pdf"),
    ]

    corpus = [(path, path.read_bytes()) for path in paths]
    expected_hashes = {sha256(data).hexdigest() for _, data in corpus}

    with connect_database() as connection:
        target = connection.execute(
            "SELECT current_database(), current_user"
        ).fetchone()
        if target != ("ai_knowledge_assistant_eval", "eval_user"):
            raise RuntimeError(f"Unexpected evaluation database {target}")
        
        existing_hashes = {
            row[0] for row in connection.execute("SELECT content_sha256 FROM documents")
        }
        if existing_hashes - expected_hashes:
            raise RuntimeError("The evaluation database contains PDFs outside this corpus")

    for path, data in corpus:
        chunks, outcomes = inspect_pdf(BytesIO(data))
        if not chunks:
            raise RuntimeError(f"No text in {path.name}")
        document_id = index_document(
            path.name, data, [(page, text) for page, text, _ in chunks],
            page_outcomes=outcomes, chunk_starts=[start for _, _, start in chunks],
        )
        pages = sorted({page for page, _, _ in chunks})
        print(path.name, f"id={document_id}", f"pages={pages}", sha256(data).hexdigest())


if __name__ == "__main__":
    main()