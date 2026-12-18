"""Run the frozen inputs through the application without exposing annotations."""
from contextlib import nullcontext
import json

from ai_knowledge_assistant import storage
from ai_knowledge_assistant.worker import process_next
from .score import ROOT


def collect(client, db, patch, gold, output, modes, *, simulated, meter=None):
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    patch.setenv("KNOWLEDGE_DB_PASSWORD", "unused")
    patch.setattr(storage, "connect", lambda **kwargs: nullcontext(db))
    with db.transaction(force_rollback=True):
        for table in ("documents", "document_chunks", "research_reports", "deleted_report_versions"):
            db.execute(f"CREATE TEMP TABLE {table} (LIKE public.{table} INCLUDING ALL) ON COMMIT DROP")
        for pdf in sorted(ROOT.glob("*.pdf")):
            result = client.post("/documents/upload", files={"file": (pdf.name, pdf.read_bytes())})
            result.raise_for_status()
        docs = {d["filename"]: d for d in client.get("/documents").json()}
        if len(docs) != 5 or sum(d["coverage"]["indexed_pages"] for d in docs.values()) != 24:
            raise ValueError("Frozen corpus coverage mismatch")
        for mode in modes:
            for case in gold["cases"]:
                scope = [docs[name] for name in case["scope"]]
                request = {"keyword": ", ".join(case["terms"]), "mode": mode.lower(),
                           "document_revisions": {str(d["document_id"]): d["revision"] for d in scope}}
                submission = client.post("/reports", json=request)
                submission.raise_for_status()
                if not process_next(db):
                    raise RuntimeError("Worker did not acquire the isolated queue")
                report = client.get("/reports/" + submission.json()["id"]).json()
                row = {**report, "report_id": report["id"], "id": case["id"], "mode": mode,
                       "simulated": simulated}
                rows.append(row)
                (output / f"{mode}-{case['id']}.json").write_text(
                    json.dumps(row, ensure_ascii=False), encoding="utf-8")
                if meter:
                    print(mode, case["id"], report["status"], meter.measured, flush=True)
                    if meter.stopped:
                        raise RuntimeError(meter.stopped)
    return rows
