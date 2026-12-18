"""Opt-in, single-run budget control. Amounts are integer microdollars."""
import argparse
import json
from math import ceil
import os
from pathlib import Path

import httpx


class BudgetStop(RuntimeError):
    pass


class Budget:
    def __init__(self, limit):
        if not 0 < limit <= 2_000_000:
            raise BudgetStop("Expected a positive limit of at most USD 2.")
        self.stopped = None
        self.limit = limit
        self.committed = self.measured = 0

    @staticmethod
    def cost(model, inputs, outputs):
        if model == "gpt-5.4-mini":
            return ceil(inputs * .75 + outputs * 4.5)
        if model == "text-embedding-3-small" and outputs == 0:
            return ceil(inputs * .02)
        raise BudgetStop("Unpriced model")

    def reserve(self, model, inputs, outputs):
        amount = ceil(self.cost(model, inputs, outputs) * 1.5)
        if self.committed + amount >= self.limit:
            raise BudgetStop("Insufficient budget for another request")
        self.committed += amount
        return amount

    def settle(self, reserved, model, inputs, outputs):
        actual = self.cost(model, inputs, outputs)
        self.measured += actual
        self.committed += ceil(actual * 1.5) - reserved


class MeteredClient(httpx.Client):
    """Bound each synchronous OpenAI request, including ingestion and failed attempts."""

    def __init__(self, budget, **kwargs):
        self.budget = budget
        super().__init__(**kwargs)

    def send(self, request, **kwargs):
        if self.budget.stopped:
            raise BudgetStop(self.budget.stopped)
        body = json.loads(request.content)
        model = body["model"]
        endpoint = str(request.url)
        cap = body.get("max_completion_tokens", body.get("max_tokens"))
        if endpoint == "https://api.openai.com/v1/embeddings" and model == "text-embedding-3-small":
            cap = 0
        elif (endpoint != "https://api.openai.com/v1/chat/completions" or model != "gpt-5.4-mini"
              or not isinstance(cap, int) or not 1 <= cap <= 2048 or body.get("n", 1) != 1):
            self.budget.stopped = "Unexpected endpoint, model or output limit"
            raise BudgetStop(self.budget.stopped)
        try:
            # Serialized UTF-8 bytes plus framing headroom bound these small text-only requests.
            reserved = self.budget.reserve(model, len(request.content) + 2048, cap)
        except BudgetStop as exc:
            self.budget.stopped = str(exc)
            raise
        kwargs["follow_redirects"] = False
        response = super().send(request, **kwargs)
        response.read()
        if response.is_success:
            usage = response.json().get("usage", {})
            if "prompt_tokens" in usage and (not cap or "completion_tokens" in usage):
                self.budget.settle(reserved, model, usage["prompt_tokens"], usage.get("completion_tokens", 0))
        elif response.status_code not in (408, 500, 502, 503, 504):
            self.budget.stopped = f"Provider returned HTTP {response.status_code}"
        return response


def main():
    parser = argparse.ArgumentParser(description="One approved Balanced run on the frozen synthetic PDFs.")
    parser.add_argument("--approved-usd", required=True, choices=["2"])
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    import psycopg
    from pytest import MonkeyPatch
    from fastapi.testclient import TestClient
    from ai_knowledge_assistant import answering, embeddings
    from ai_knowledge_assistant.main import app
    from .harness import collect
    from .score import verify

    gold = verify()
    meter = Budget(2_000_000)
    args.output.mkdir(parents=True, exist_ok=False)
    chat, embed = answering.ChatOpenAI, embeddings.OpenAIEmbeddings
    with psycopg.connect(host="127.0.0.1", port=5434, dbname="ai_knowledge_assistant_test",
                         user="test_user", password=os.environ["KNOWLEDGE_TEST_DB_PASSWORD"]) as db, \
            MonkeyPatch.context() as patch, MeteredClient(meter) as http, TestClient(app) as client:
        patch.setattr(answering, "ChatOpenAI", lambda **kw: chat(
            **kw, http_client=http, max_tokens=2048, use_responses_api=False))
        patch.setattr(embeddings, "OpenAIEmbeddings", lambda **kw: embed(
            **kw, http_client=http, check_embedding_ctx_length=False))
        try:
            collect(client, db, patch, gold, args.output, ("Balanced",), simulated=False, meter=meter)
        finally:
            (args.output / "budget.json").write_text(json.dumps(vars(meter)), encoding="utf-8")
            print(vars(meter), flush=True)


if __name__ == "__main__":
    main()
