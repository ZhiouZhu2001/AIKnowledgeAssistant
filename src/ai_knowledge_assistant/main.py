from typing import BinaryIO, Annotated
import subprocess
from io import BytesIO

from .embeddings import EmbeddingTimeoutError
from langchain_text_splitters import RecursiveCharacterTextSplitter
from fastapi import FastAPI, UploadFile, HTTPException, Form
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from starlette.concurrency import run_in_threadpool

from .ingestion import index_document

MAX_OCR_PAGES = 10 # Maximo 10 paginas
MAX_UPLOAD_SIZE = 10 * 1024 * 1024  # 10 MiB
MAX_REQUEST_SIZE = 12 * 1024 * 1024 # 12 MiB

app = FastAPI(
    title="AI Knowledge Assistant",
    description="An AI-powered knowledge assistant that provides information and answers to user queries.",
    version="0.1.0",
)

@app.get("/health")
async def health_check():
    return {"status": "healthy"}

def extract_pdf_pages(stream: BinaryIO) -> list[tuple[int, str]]:
    reader = PdfReader(stream)
    return [
        (page_number, page.extract_text().strip())
        for page_number, page in enumerate(reader.pages, start=1)
    ]

def extract_pdf_chunks(stream: BinaryIO) -> list[tuple[int, str]]:
    text_splitter = RecursiveCharacterTextSplitter(
        chunk_size=800,
        chunk_overlap=100,
    )
    chunks = []
    for page_number, text in extract_pdf_pages(stream):
        for chunk in text_splitter.split_text(text):
            chunks.append((page_number, chunk))
    return chunks

def find_ocr_pages(
    stream: BinaryIO, chunks: list[tuple[int, str]]
) -> list[int]:
    text_pages = {page_number for page_number, _ in chunks}
    return [
        page_number
        for page_number, page in enumerate(PdfReader(stream).pages, start=1)
        if page_number not in text_pages and len(page.images) > 0
    ]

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
        chunks = await run_in_threadpool(extract_pdf_chunks, file.file)
        ocr_pages = []
        if ocr:
            ocr_pages = await run_in_threadpool(find_ocr_pages, file.file, chunks)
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
            chunks = await run_in_threadpool(extract_pdf_chunks, BytesIO(recognized_pdf))
        except FileNotFoundError as exc:
            raise HTTPException(status_code=503, detail="OCR is unavailable") from exc

        except subprocess.TimeoutExpired as exc:
            raise HTTPException(status_code=504, detail="OCR timed out") from exc
        
        except (subprocess.CalledProcessError, PdfReadError) as exc:
            raise HTTPException(status_code=502, detail="OCR failed") from exc
    
    if not chunks:
        raise HTTPException(status_code=422, detail="PDF has no extractable text")

    await file.seek(0)
    pdf_bytes = await file.read()
    filename = file.filename or "document.pdf"

    try:
        document_id = await run_in_threadpool(
            index_document, filename, pdf_bytes, chunks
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