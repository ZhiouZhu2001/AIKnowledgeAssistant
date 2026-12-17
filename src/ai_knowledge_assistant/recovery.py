"""Persist validated work at model batch boundaries."""
from psycopg.types.json import Jsonb

from .report_markdown import quoted, render
from .synthesis import Claim


def save(cursor, job, **changes):
    job["recovery"].update(changes)
    cursor.execute("UPDATE research_reports SET recovery = recovery || %s WHERE id = %s",
                   (Jsonb(changes), job["id"]))


def verified(state):
    return {item["passage"]: Claim.model_validate(item) for item in state.get("verified", [])}


def incomplete(job, message, status="failed"):
    state = job["recovery"]
    evidence = state.get("evidence", {})
    hits = evidence.get("hits", [])
    done = state.get("done", 0)
    names = {doc["document_id"]: doc["filename"] for doc in job["scope"]}
    pending = hits[done:]
    if not evidence and job["checkpoint"]:
        reviewed = {(item["id"], item["term"]) for item in (job["judgments"] or [])}
        pending = [hit for i, hit in enumerate(job["checkpoint"]["hits"], 1)
                   if any("Semantic match" in types and (i, term) not in reviewed
                          for term, types in hit["matches"].items())]
    gaps = dict.fromkeys(f"{names[hit['document_id']]} · Page {page}"
                         for hit in pending for page in hit["pages"])
    diagnostic = f"{message} Stage: {job['stage']}. Request ID: {job['request_id']}. "
    diagnostic += "Retry unfinished work."
    if gaps:
        diagnostic += " Unresolved: " + ", ".join(gaps)
    markdown = None
    if done:
        es = job["report_language"] == "es"
        title = "# Informe parcial" if es else "# Partial report"
        body = render(job, **{**evidence, "hits": hits[:done]}, accepted=verified(state),
                      language=job["report_language"])
        markdown = "\n\n".join([title, quoted(diagnostic), body])
        if status == "failed":
            status = "partial"
    return status, markdown, diagnostic
