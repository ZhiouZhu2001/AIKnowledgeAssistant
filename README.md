# AI Knowledge Assistant

A Python-based backend project for building a reliable, testable AI knowledge assistant.

The project is being developed incrementally, with an emphasis on clean architecture, automated testing, error handling, and reproducible development environments.

## Current Features

- REST API built with FastAPI
- Health check endpoint
- API tests using pytest and FastAPI TestClient
- Reusable test fixtures
- Dependency management with uv

## Tech Stack

- Python 3.11
- FastAPI
- Uvicorn
- pytest
- HTTPX
- uv

## Getting Started

### Prerequisites

Install [uv](https://docs.astral.sh/uv/).

### Installation

Clone the repository and navigate to the project directory.

Install dependencies:

```bash
uv sync
```

### Run the API

```bash
uv run uvicorn ai_knowledge_assistant.main:app --reload
```

API documentation:

http://127.0.0.1:8000/docs

Health endpoint:

http://127.0.0.1:8000/health

### Run with Docker Compose

Set `KNOWLEDGE_DB_PASSWORD` in your local `.env`, then run:

```powershell
docker compose up -d --build
```

Open http://127.0.0.1:8080 and click the backend check button.

The development database uses port `5433`. The `test` and `eval`
profiles use ports `5434` and `5435`, respectively. Set a separate
password for each profile you use. Enable `vector` once in each new database.

To stop all local services while keeping their data volumes:

```powershell
docker compose --profile test --profile eval stop
```

## Running Tests

```bash
uv run pytest -v
```
The current test suite covers:

| Test Case | Expected Result |
|---|---|
| Health endpoint | HTTP 200 |
| Unknown endpoint | HTTP 404 |
| Unsupported HTTP method | HTTP 405 |
| JSON response content type | application/json |

## Planned Features

- PDF document ingestion
- Text chunking and embeddings
- Vector-based document retrieval
- Retrieval-Augmented Generation (RAG)
- Evaluation datasets
- Failure analysis and error handling
- Reproducible AI evaluation reports

## Engineering Approach

The project follows an incremental development process:

1. Implement a small feature.
2. Define expected behavior.
3. Write automated tests.
4. Identify failure cases.
5. Improve the implementation.
6. Document the results.

## Project Status

**v0.1.0 — Initial FastAPI backend and automated API tests.**

The RAG and LLM components are not yet implemented.