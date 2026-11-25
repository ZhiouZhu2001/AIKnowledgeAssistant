import pytest
from fastapi.testclient import TestClient

from ai_knowledge_assistant.main import app

@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client

def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--db-integration",
        action="store_true",
        help="Run tests against the local PostgreSQL test database.",
    )


