import argparse
import json
from hashlib import sha256
from pathlib import Path
from time import perf_counter

from langsmith import tracing_context

from ai_knowledge_assistant.answer_graph import build_answer_graph
from ai_knowledge_assistant.answering import (
    create_chat_model,
    generate_answer_draft,
    rewrite_question,
)
from ai_knowledge_assistant.retrieval import retrieve_chunks
from ai_knowledge_assistant.storage import connect_database

from  seed import configure_eval_db

def evaluate_case(case: dict, *, top_k: int, min_score: float) -> dict:
    rounds = []
    state = {}
    error_type = None
    started_at = perf_counter()

    try:
        with tracing_context(enabled=False, parent=False), connect_database() as db:
            def retrieve(query: str):
                candidates = []
                rounds.append(candidates)
                hits = retrieve_chunks(db, query, top_k=top_k)
                candidates.extend(
                    {
                        "filename": hit.filename,
                        "page_number": hit.page_number,
                        "score": round(hit.score, 4),
                    }
                    for hit in hits
                )
                return hits
            
            def generate(question, hits):
                return generate_answer_draft(question, hits, create_chat_model())

            def rewrite(question):
                return rewrite_question(question, create_chat_model())
            
            graph = build_answer_graph(
                retrieve, generate, rewrite=rewrite, min_score=min_score
            )

            state = graph.invoke({"question": case["question"]})
    except Exception as exc:
        error_type = type(exc).__name__

    latency_ms = round((perf_counter() - started_at) * 1000, 1)
    result = state.get("result")
    citations = [citation.model_dump() for citation in result.citations] if result else []

    expected = {
        (fact["filename"], fact["page_number"]) for fact in case["expected_facts"]
    }
    retrieved = {
        (hit["filename"], hit["page_number"]) for hit in (rounds[-1] if rounds else []) 
    }
    cited = {(item["filename"], item["page_number"]) for item in citations}

    return {
        **case,
        "status": state.get("status", "error"),
        "retrieval_rounds": rounds,
        "retrieval_hit": expected <= retrieved if expected else None,
        "citations_match": cited == expected if expected else None,
        "facts_correct": None,
        "answer": result.answer if result else None,
        "citations": citations,
        "latency_ms": latency_ms,
        "error_type": error_type,
    }

def verify_evaluation_corpus() -> dict:
    frozen = json.loads(Path("evaluation/frozen.json").read_text(encoding="utf-8"))
    expected_documents = set()

    for filename, digest in frozen.items():
        path = Path(filename)
        if sha256(path.read_bytes()).hexdigest() != digest:
            raise SystemExit(f"Frozen file changed: {filename}")
        if path.suffix == ".pdf":
            expected_documents.add((path.name, digest))
    
    with connect_database() as db:
        target = db.execute("SELECT current_database(), current_user").fetchone()
    
        if target != ("ai_knowledge_assistant_eval", "eval_user"):
            raise SystemExit(f"Unexpected evaluation database: {target}")
        
        actual = set(db.execute("SELECT filename, content_sha256 FROM documents").fetchall())

        if actual != expected_documents:
            raise SystemExit("Evaluation database does not match the frozen PDF corpus")

    return frozen

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--min-score", type=float, default=0.35)
    args = parser.parse_args()

    if args.output.exists():
        raise SystemExit(f"Output already exists: {args.output}")

    configure_eval_db()
    frozen = verify_evaluation_corpus()
    cases = [
        json.loads(line)
        for line in args.cases.read_text(encoding="utf-8-sig").splitlines()
        if line.strip()
    ]

    report = {
        "settings": {
            "top_k": args.top_k,
            "min_score": args.min_score,
            "embedding_model": "text-embedding-3-small",
            "chat_model": "gpt-5.4-mini",
            "chunk_size": 800,
            "chunk_overlap": 100,
        },
        "question_set": args.cases.as_posix(),
        "question_set_sha256": sha256(args.cases.read_bytes()).hexdigest(),
        "frozen_files": frozen,
        "cases": [],
    }

    for case in cases:
        row = evaluate_case(case, top_k=args.top_k, min_score=args.min_score)
        report["cases"].append(row)
        print(row["id"], row["status"], f'{row["latency_ms"]} ms', flush=True)

    with args.output.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
        file.write("\n")


if __name__ == "__main__":
    main()
    