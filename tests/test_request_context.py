from uuid import UUID

import ai_knowledge_assistant.main as app_module

def test_request_ids_are_unique_on_success_and_validation_error(client) -> None:
    success = client.get("/health")
    invalid = client.post("/ask", json={"question": ""})

    assert success.status_code == 200
    assert invalid.status_code == 422
    assert UUID(success.headers["x-request-id"]) != UUID(invalid.headers["x-request-id"])


def test_unhandled_error_keeps_request_id_without_leaking_details(
    client, monkeypatch, caplog
) -> None:
    marker = "private-test-marker"

    def fail(_question: str, *, request_id: str, **scope):
        raise RuntimeError(marker)
    
    monkeypatch.setattr(app_module, "run_answer_graph", fail)
    response = client.post("/ask", json={"question": "When are receipts due?"})

    assert response.status_code == 500
    assert response.json() == {
        "detail": "Internal server error"
    }
    assert response.headers["x-request-id"] in caplog.text
    assert "RuntimeError" in caplog.text
    assert marker not in response.text
    assert marker not in caplog.text