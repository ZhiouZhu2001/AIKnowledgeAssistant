import json
import logging
from time import perf_counter
from uuid import uuid4

from typing import BinaryIO, Annotated, Literal
import subprocess
from io import BytesIO

from openai import APIError
from psycopg import OperationalError
from pydantic import BaseModel, Field, StringConstraints, model_validator
from langchain_text_splitters import RecursiveCharacterTextSplitter
from fastapi import FastAPI, UploadFile, HTTPException, Form, Request
from fastapi.responses import JSONResponse
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from starlette.concurrency import run_in_threadpool

from .embeddings import EmbeddingTimeoutError
from .answer_graph import run_answer_graph
from .ingestion import index_document
from .reports import router as reports_router
from .answering import ChatModelTimeoutError, GroundedAnswer, InvalidCitationError
from .storage import IndexedDocument, StaleSelectionError, connect_database, list_indexed_documents


MAX_OCR_PAGES = 10 # Maximo 10 paginas
MAX_UPLOAD_SIZE = 10 * 1024 * 1024  # 10 MiB
MAX_REQUEST_SIZE = 12 * 1024 * 1024 # 12 MiB

app = FastAPI(
    title="AI Knowledge Assistant",
    description="An AI-powered knowledge assistant that provides information and answers to user queries.",
    version="0.1.0",
)

app.include_router(reports_router)

request_logger = logging.getLogger("uvicorn.error.request")
@app.middleware("http")
async def track_request(request: Request, call_next):
    request_id = uuid4().hex
    request.state.request_id = request_id
    started_at = perf_counter()
    error_type = None
    try:
        response = await call_next(request)
    except Exception as exc:
       error_type = type(exc).__name__
       response = JSONResponse(
            status_code=500,
            content={"detail": "Internal server error"},
        )
    
    response.headers["x-request-id"] = request_id
    event = {
        "event": "http_request",
        "request_id": request_id,
        "method": request.method,
        "route": getattr(request.scope.get("route"),"path", "unmatched"),
        "status_code": response.status_code,
        "duration_ms": round((perf_counter() - started_at) * 1000, 1),
    }

    if error_type is not None:
        event["error_type"] = error_type
    
    level = logging.ERROR if response.status_code >= 500 else logging.INFO
    request_logger.log(level, "%s", json.dumps(event))
    return response

@app.get("/health")
async def health_check():
    return {"status": "healthy"}

def inspect_pdf(stream: BinaryIO) -> tuple[list[tuple[int, str, int]], list[str]]:
    text_splitter = RecursiveCharacterTextSplitter(
        chunk_size=800,
        chunk_overlap=100,
        add_start_index=True,
    )
    chunks = []
    outcomes = []
    for number, page in enumerate(PdfReader(stream).pages, start=1):
        try:
            parts = text_splitter.create_documents([page.extract_text()])
            has_images = not parts and len(page.images) > 0
        except PdfReadError:
            outcomes.append("extraction_failed")
            continue
        if parts:
            outcomes.append("text")
            chunks.extend(
                (number, part.page_content, part.metadata["start_index"]) for part in parts
            )
        else:
            outcomes.append("ocr_disabled" if has_images else "no_text")
    return chunks, outcomes


def run_pdf_ocr(pdf_bytes: bytes, page_numbers: list[int]) -> bytes:
    result = subprocess.run(
        ["ocrmypdf", "-l", "eng", "--output-type", "pdf", "--optimize","0", "--pages", ",".join(str(number) for number in page_numbers), "--force-ocr", "-", "-"],
        input=pdf_bytes,
        capture_output=True,
        check=True,
        timeout=45,
    )
    return result.stdout

@app.post("/documents/upload", max_body_size=MAX_REQUEST_SIZE)
async def upload_document(file: UploadFile, ocr: Annotated[bool, Form()] = False,
):
    if file.size == 0:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    
    if file.size is not None and file.size > MAX_UPLOAD_SIZE:
        raise HTTPException(status_code=413, detail="PDF exceeds the 10 MiB limit")
    
    header = await file.read(5)
    if header != b"%PDF-":
        raise HTTPException(status_code=415, detail="Only PDF files are supported")
    
    try:
        chunks, outcomes = await run_in_threadpool(inspect_pdf, file.file)
        ocr_pages = [
            number for number, outcome in enumerate(outcomes, start=1)
            if ocr and outcome == "ocr_disabled"
        ]
    except PdfReadError as exc:
        raise HTTPException(status_code=422, detail="PDF could not be parsed") from exc

    if len(ocr_pages) > MAX_OCR_PAGES:
        raise HTTPException(
            status_code=413,
            detail=f"OCR supports at most {MAX_OCR_PAGES} pages per upload",
        )

    if ocr_pages:
        await file.seek(0)
        try: 
            recognized_pdf = await run_in_threadpool(run_pdf_ocr, await file.read(), ocr_pages)
            recognized_chunks, _ = await run_in_threadpool(
                inspect_pdf, BytesIO(recognized_pdf)
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=503, detail="OCR is unavailable") from exc

        except subprocess.TimeoutExpired as exc:
            raise HTTPException(status_code=504, detail="OCR timed out") from exc
        
        except (subprocess.CalledProcessError, PdfReadError) as exc:
            raise HTTPException(status_code=502, detail="OCR failed") from exc

        ocr_chunks = [
            (page, text, start)
            for page, text, start in recognized_chunks
            if page in ocr_pages
        ]
        if {page for page, _, _ in ocr_chunks} != set(ocr_pages):
            detail = (
                "PDF has no extractable text"
                if not chunks and not ocr_chunks
                else "OCR did not extract text from every selected page"
            )
            raise HTTPException(status_code=422, detail=detail)

        for page in ocr_pages:
            outcomes[page - 1] = "ocr"
        chunks = sorted([*chunks, *ocr_chunks], key=lambda chunk: chunk[0])
    
    if not chunks:
        raise HTTPException(status_code=422, detail="PDF has no extractable text")

    await file.seek(0)
    pdf_bytes = await file.read()
    filename = file.filename or "document.pdf"

    try:
        document_id = await run_in_threadpool(
            index_document, filename, pdf_bytes,
            [(page, text) for page, text, _ in chunks],
            chunk_starts=[start for _, _, start in chunks],
            ocr_pages=ocr_pages, page_outcomes=outcomes
        )
    
    except EmbeddingTimeoutError as exc:
        raise HTTPException(
            status_code = 504, detail="Embedding request timed out"
        ) from exc


    return {
        "document_id": document_id,
        "filename": file.filename,
        "size_bytes": file.size,
        "status": "ready"
    }

DocumentId = Annotated[int, Field(strict=True, gt=0, le=2**63 - 1)]


class AskRequest(BaseModel):
    document_revisions: dict[int, str] | None = None
    document_ids: list[DocumentId] | None = Field(default=None, min_length=1)
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
    ]

    @model_validator(mode="after")
    def check_revisions(self):
        if self.document_revisions is not None and (
            self.document_ids is None or self.document_revisions.keys() != set(self.document_ids)
        ):
            raise ValueError("Revisions must match the selected document IDs.")
        return self


class AskResponse(GroundedAnswer):
    status: Literal["answered", "empty_knowledge_base", "insufficient_evidence"]


@app.post("/ask", response_model=AskResponse)
def ask(body: AskRequest, request: Request) -> AskResponse:
    try:
        state = run_answer_graph(
            body.question, request_id=request.state.request_id,
            document_ids=body.document_ids, document_revisions=body.document_revisions,
        )
    except StaleSelectionError as exc:
        raise HTTPException(
            status_code=409, detail={"stale_document_ids": exc.document_ids}
        ) from exc
    except (EmbeddingTimeoutError, ChatModelTimeoutError) as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except InvalidCitationError as exc:
        raise HTTPException(status_code=502, detail="Answer citation validation failed") from exc
    except APIError as exc:
        raise HTTPException(status_code=502, detail="Model provider error") from exc
    except OperationalError as exc:
        raise HTTPException(status_code=503, detail="Database is unavailable") from exc

    status = state["status"]
    if status == "answered":
        result = state["result"]
        return AskResponse(
            status=status,
            answer=result.answer,
            citations=result.citations,
        )
    message = {
        "empty_knowledge_base": "Upload a PDF first.",
        "insufficient_evidence": "I couldn't find enough evidence in the uploaded PDFs.",
    }[status]
    return AskResponse(status=status, answer=message, citations=[])

@app.get("/documents", response_model=list[IndexedDocument])
def get_documents() -> list[IndexedDocument]:
    try:
        with connect_database() as connection:
            return list_indexed_documents(connection)
    except OperationalError as exc:
        raise HTTPException(status_code=503, detail="Database is unavailable") from exc