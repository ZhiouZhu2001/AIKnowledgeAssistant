"""Persist provider counters separately from projections and wall-clock waiting time."""
import json
import os
import re
from contextlib import contextmanager
from math import isfinite
from time import perf_counter

from openai import APIConnectionError, RateLimitError
from psycopg.types.json import Jsonb


def counters():
    return dict(input_tokens=0, output_tokens=0, embedding_tokens=0,
                requests=0, retries=0, elapsed_ms=0)


TOKEN_KEYS = ("input_tokens", "output_tokens", "embedding_tokens")


def configured_rates():
    try:
        rates = json.loads(os.getenv("RESEARCH_PRICING", ""))
        if not re.fullmatch("[A-Z]{3}", rates["currency"]):
            return None
        if all(type(rates[k]) in (int, float) and isfinite(rates[k]) and rates[k] >= 0
               for k in TOKEN_KEYS):
            return {k: rates[k] for k in (*TOKEN_KEYS, "currency")}
    except (ValueError, KeyError, TypeError, OverflowError):
        return None


class Cancelled(Exception):
    pass


class Usage:
    def __init__(self, cursor, job):
        self.cursor = cursor
        self.job_id = job["id"]
        self.manifest = job.get("manifest")
        self.rates = job["usage"]["rates_per_million"] if job["usage"] else configured_rates()
        self.stages = (job["usage"] or {}).get("stages", {})

    @contextmanager
    def stage(self, name):
        row = self.stages.setdefault(name, counters())
        start = perf_counter()
        try:
            yield
        finally:
            if row["elapsed_ms"] is not None:
                row["elapsed_ms"] += round((perf_counter() - start) * 1000)
            self.save()

    def save(self, stages=None):
        stages = stages or self.stages
        total = counters()
        for key in total:
            values = [row[key] for row in stages.values()]
            total[key] = None if None in values else sum(values)
        data = {"total": total, "stages": stages, "estimated_cost": None}
        data["rates_per_million"] = self.rates
        if self.rates and total["requests"] and all(total[k] is not None for k in TOKEN_KEYS):
            amount = sum(total[k] * self.rates[k] for k in TOKEN_KEYS) / 1_000_000
            data["estimated_cost"] = {"amount": amount, "currency": self.rates["currency"]}
        self.cursor.execute("UPDATE research_reports SET usage = %s WHERE id = %s",
                            (Jsonb(data), self.job_id))

    def request(self, stage, operation, *, embedding=False):
        """Retry a transient provider failure once, without replaying earlier stages."""
        row = self.stages[stage]
        for attempt in range(2):
            self.cursor.execute("SELECT cancel_requested FROM research_reports WHERE id = %s",
                                (self.job_id,))
            if self.cursor.fetchone()["cancel_requested"]:
                raise Cancelled()
            row["requests"] += 1
            row["retries"] += attempt
            # If the session is lost, the request was attempted but its usage is unknown.
            pending = {**row, "elapsed_ms": None}
            record_tokens(pending, {}, embedding)
            self.save({**self.stages, stage: pending})
            try:
                response = operation()
            except Exception as exc:
                body = getattr(exc, "body", None)
                usage = body.get("usage") if isinstance(body, dict) else None
                record_tokens(row, usage or {}, embedding)
                transient = (isinstance(exc, (TimeoutError, APIConnectionError, RateLimitError))
                             or getattr(exc, "status_code", None) in (408, 429, 500, 502, 503, 504))
                if attempt or not transient or getattr(exc, "code", None) == "insufficient_quota":
                    raise
                continue
            if embedding:
                tokens = {"prompt_tokens": getattr(getattr(response, "usage", None), "prompt_tokens", None)}
            else:
                tokens = getattr(response["raw"], "usage_metadata", None) or {}
            record_tokens(row, tokens, embedding)
            if self.manifest:
                kind = "embedding" if embedding else "chat"
                model = self.manifest["models"][kind]
                metadata = {} if embedding else getattr(response["raw"], "response_metadata", {}) or {}
                revision = getattr(response, "model", None) if embedding else metadata.get("model_name")
                if (isinstance(revision, str) and revision.startswith(model["name"] + "-")
                        and re.fullmatch(r"[a-zA-Z0-9._-]{1,128}", revision)
                        and revision != model["revision"]):
                    model["revision"] = revision
                    self.cursor.execute("UPDATE research_reports SET manifest = %s WHERE id = %s",
                                        (Jsonb(self.manifest), self.job_id))
            return response


def record_tokens(row, tokens, embedding):
    names = ({"embedding_tokens": "prompt_tokens"} if embedding else
             {"input_tokens": "prompt_tokens", "output_tokens": "completion_tokens"})
    for key, alias in names.items():
        value = tokens.get(key, tokens.get(alias))
        if row[key] is None or not isinstance(value, int) or value < 0:
            row[key] = None
        else:
            row[key] += value
