from io import BytesIO
from pathlib import Path
from subprocess import TimeoutExpired

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter

import ai_knowledge_assistant.main as app_module
from ai_knowledge_assistant.embeddings import EmbeddingTimeoutError


@pytest.fixture(autouse=True)
def index_calls(monkeypatch: pytest.MonkeyPatch):
    calls=[]

    def fake_index_document(filename, pdf_bytes, chunks, *, ocr_pages=(), page_outcomes=None, chunk_starts=None):
        calls.append((filename, pdf_bytes, chunks, ocr_pages))
        return 42

    monkeypatch.setattr(app_module, "index_document", fake_index_document)
    return calls

def test_upload_requires_document(client: TestClient):
    response = client.post("/documents/upload", files={})
    assert response.status_code == 422
    assert any(
        error["loc"] == ["body", "file"] for error in response.json()["detail"]
    )

def test_upload_rejects_empty_file(client: TestClient):
    response = client.post("/documents/upload", files={"file": ("empty.pdf", b"","application/pdf")})
    assert response.status_code == 400
    assert response.json()["detail"] == "Uploaded file is empty."

def test_upload_rejects_non_pdf_content(client: TestClient):
    response = client.post(
        "/documents/upload",
        files={"file": ("fake.pdf", b"just plain text", "application/pdf")},
    )

    assert response.status_code == 415
    assert response.json()["detail"] == "Only PDF files are supported"


def test_upload_rejects_oversized_pdf(client: TestClient):
    header = b"%PDF-1.7\n"
    content = header + b"x" * (10 * 1024 * 1024 + 1 - len(header))

    response = client.post(
        "/documents/upload",
        files={"file": ("large.pdf", content, "application/pdf")},
    )

    assert response.status_code == 413
    assert response.json()["detail"] == "PDF exceeds the 10 MiB limit"


def test_upload_rejects_oversized_request_body(client: TestClient):
    header = b"PDF-1.7\n"
    content = header + b"x" * (6 * 1024 * 1024 - len(header))

    response = client.post(
        "/documents/upload",
        files={
            "file": ("first.pdf", content, "application/pdf"),
            "extra": ("second.pdf", content, "application/pdf"),
        },
    )

    assert response.status_code == 413


def test_upload_accepts_valid_pdf(client: TestClient, index_calls):
    sample = Path(__file__).parent / "fixtures" / "test-sample.pdf"
    pdf_bytes = sample.read_bytes()
    response = client.post(
        "/documents/upload",
        files={"file": ("sample.pdf", pdf_bytes, "application/pdf")},
    )

    assert response.status_code == 200
    assert response.json() == {
        "document_id": 42,
        "filename": "sample.pdf",
        "size_bytes": len(pdf_bytes),
        "status": "ready",
    }

    [(filename, indexed_bytes, chunks, ocr_pages)] = index_calls
    assert filename == "sample.pdf"
    assert indexed_bytes == pdf_bytes
    assert {page for page, _ in chunks} == {1, 3} 
    assert not ocr_pages

def test_upload_rejects_corrupted_pdf(client: TestClient, index_calls):
    response = client.post(
        "/documents/upload",
        files={"file": ("corrupted.pdf", b"%PDF-1.7\n%CorruptedContent", "application/pdf")},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "PDF could not be parsed"
    
    assert not index_calls

def test_upload_rejects_pdf_without_text(client: TestClient):
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    with BytesIO() as buffer:
        writer.write(buffer)
        pdf_bytes = buffer.getvalue()

    response = client.post(
        "/documents/upload",
        files={"file": ("blank.pdf", pdf_bytes, "application/pdf")},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "PDF has no extractable text"


def test_upload_reports_ocr_unavailable(client: TestClient, monkeypatch):
    sample = Path(__file__).parent / "fixtures" / "scanned-sample.pdf"

    def missing_ocr(pdf_bytes: bytes, _page_numbers: list[int]) -> bytes:
        raise FileNotFoundError("OCR tool not found")

    monkeypatch.setattr(app_module, "run_pdf_ocr", missing_ocr)

    response = client.post(
        "/documents/upload",
        data = {"ocr": "true"},
        files={"file": ("scanned.pdf", sample.read_bytes(), "application/pdf")}
    )

    assert response.status_code == 503
    assert response.json()["detail"] == "OCR is unavailable"


def test_upload_accepts_scan_after_ocr(client: TestClient, monkeypatch):
    fixtures = Path(__file__).parent / "fixtures"
    scanned = (fixtures / "scanned-sample.pdf").read_bytes()
    recognized = (fixtures / "scanned-sample-ocr.pdf").read_bytes()

    def fake_ocr(pdf_bytes: bytes, _page_numbers: list[int]) -> bytes:
        assert pdf_bytes == scanned
        return recognized

    monkeypatch.setattr(app_module, "run_pdf_ocr", fake_ocr)

    response = client.post(
        "/documents/upload",
        data={"ocr": "true"},
        files={"file": ("scanned.pdf", scanned, "application/pdf")},
    )

    assert response.status_code == 200
    assert response.json()["filename"] == "scanned.pdf"

def test_uplaod_ocr_selects_only_image_pages(client: TestClient, monkeypatch, index_calls):
    fixtures = Path(__file__).parent / "fixtures"
    original = (fixtures / "mixed-sample.pdf").read_bytes()
    recognized = (fixtures / "mixed-sample-ocr.pdf").read_bytes()
    selected_pages = []

    def fake_ocr(_pdf_bytes: bytes, page_numbers: list[int]) -> bytes:
        selected_pages.extend(page_numbers)
        return recognized

    monkeypatch.setattr(app_module, "run_pdf_ocr", fake_ocr)

    response = client.post(
        "/documents/upload",
        data={"ocr":"true"},
        files={"file":("mixed.pdf", original, "application/pdf")},
    )

    assert response.status_code == 200
    assert selected_pages == [4]

    [(_, indexed_bytes, chunks, ocr_pages)] = index_calls
    assert indexed_bytes == original
    assert set(ocr_pages) == {4}
    assert [page for page, _ in chunks] == [1, 3, 4]

def test_upload_rejects_too_many_ocr_pages(client: TestClient, monkeypatch):
    sample = Path(__file__).parent / "fixtures" / "scanned-sample.pdf"
    writer = PdfWriter()
    writer.append(sample, pages=[0] * 11)
    with BytesIO() as buffer:
        writer.write(buffer)
        pdf_bytes = buffer.getvalue()

    def missing_ocr(_pdf_bytes: bytes, _page_numbers: list[int]) -> bytes:
        raise FileNotFoundError("ocrmypdf")
    
    monkeypatch.setattr(app_module, "run_pdf_ocr", missing_ocr)

    response = client.post(
        "/documents/upload",
        data={"ocr": "true"},
        files={"file": ("11-pages.pdf", pdf_bytes, "application/pdf")},
    )

    assert response.status_code == 413
    assert response.json()["detail"] == "OCR supports at most 10 pages per upload"

def test_upload_reports_ocr_timeout(client: TestClient, monkeypatch):
    sample = Path(__file__).parent / "fixtures" / "scanned-sample.pdf"

    def timed_out_ocr(_pdf_bytes: bytes, _page_numbers: list[int]) -> bytes:
        raise TimeoutExpired(cmd="ocrmypdf",timeout=45)

    monkeypatch.setattr(app_module, "run_pdf_ocr", timed_out_ocr)

    response = client.post(
        "/documents/upload",
        data={"ocr": "true"},
        files={"file": ("scanned.pdf", sample.read_bytes(), "application/pdf")},
    )

    assert response.status_code == 504
    assert response.json()["detail"] == "OCR timed out"

def test_upload_reports_embedding_timeout(client: TestClient, monkeypatch) -> None:
    pdf_bytes = (Path(__file__).parent / "fixtures" / "test-sample.pdf").read_bytes()

    def time_out(_filename, _pdf_bytes, chunks, *, ocr_pages=(), page_outcomes=None, chunk_starts=None):
        assert chunks
        raise EmbeddingTimeoutError("Embedding request timed out")

    monkeypatch.setattr(app_module, "index_document", time_out)
    response = client.post(
        "/documents/upload",
        files={"file": ("sample.pdf", pdf_bytes, "application/pdf")},
    )

    assert response.status_code == 504
    assert response.json() == {"detail": "Embedding request timed out"}
    assert response.headers["x-request-id"]

def test_upload_does_not_index_empty_ocr_output(
    client: TestClient, monkeypatch, index_calls
) -> None:
    scanned = (Path(__file__).parent / "fixtures" / "scanned-sample.pdf").read_bytes()
    monkeypatch.setattr(
        app_module, "run_pdf_ocr", lambda pdf_bytes, _pages: pdf_bytes
    )

    response = client.post(
        "/documents/upload",
        data={"ocr": "true"},
        files={"file": ("scanned.pdf", scanned, "application/pdf")}
    )

    assert response.status_code == 422
    assert response.json() == {"detail": "PDF has no extractable text"}
    assert index_calls == []