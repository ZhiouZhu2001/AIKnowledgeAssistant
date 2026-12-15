"""Offline evaluation of independently reviewed research reports."""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).parent


def verify():
    hashes = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    expected = {"gold.json", "rules.md"} | {file.name for file in ROOT.glob("*.pdf")}
    if set(hashes) != expected:
        raise ValueError("Incomplete freeze manifest")
    for name, digest in hashes.items():
        if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Frozen file changed: {name}")
    return json.loads((ROOT / "gold.json").read_text(encoding="utf-8"))


def review_claims(case, row, passages, hits, metrics):
    unsupported, errors, inaccurate = [], [], []
    leaks, stated = set(), set()
    documents = pages = useful = total = 0
    claims = row["claims"]
    for index, claim in enumerate(claims, 1):
        if claim["section"] not in ("executive", "finding"):
            raise ValueError("Invalid claim section")
        fact = claim["fact"]
        required = set(case["facts"].get(fact, []))
        if not required:
            inaccurate.append(index)
        else:
            stated.add(fact)
        supported = set()
        for citation in claim["citations"]:
            total += 1
            pid = citation["passage"]
            source = passages.get(pid, {})
            valid_doc = bool(source) and citation["document"] == source["document"]
            valid_page = bool(source) and citation["page"] == source["page"]
            documents += valid_doc
            pages += valid_page
            for doc in (citation["document"], source.get("document")):
                if doc and doc not in case["scope"]:
                    leaks.add(doc)
            if not valid_doc or not valid_page:
                reason = "incorrect_location"
            elif pid not in hits:
                reason = "not_retrieved"
            elif pid not in required:
                reason = "irrelevant"
            elif pid in supported:
                reason = "duplicate"
            else:
                supported.add(pid)
                useful += 1
                continue
            errors.append({"claim": index, "passage": pid, "reason": reason})
        if not required or supported != required:
            unsupported.append(index)
    metrics.update({
        "document_accuracy": (documents, total),
        "page_accuracy": (pages, total),
        "citation_precision": (useful, total),
        "citation_recall": (len(claims) - len(unsupported), len(claims)),
        "factual_accuracy": (len(claims) - len(inaccurate), len(claims)),
        "fact_recall": (len(stated), len(case["facts"])),
    })
    return {
        "unsupported_claims": unsupported,
        "inaccurate_claims": inaccurate,
        "missing_facts": sorted(case["facts"].keys() - stated),
        "citation_scope_leaks": sorted(leaks),
        "citation_errors": errors,
    }


def measure(case, row, passages):
    hits = set(row["hits"])
    relevant = {pid for ids in case["facts"].values() for pid in ids}
    direct = set(case["literal"])
    semantic = relevant - direct
    empty = not relevant
    correct_empty = empty and row["status"] == "no_matches" and not hits and not row["claims"]
    metrics = {
        "no_match_accuracy": (int(correct_empty), int(empty)),
        "direct_recall": (len(direct & hits), len(direct)),
        "semantic_recall": (len(semantic & hits), len(semantic)),
        "retrieval_precision": (len(relevant & hits), len(hits)),
    }
    return {
        **review_claims(case, row, passages, hits, metrics),
        "language": case["language"],
        "status": row["status"],
        "metrics": metrics,
        "missed": sorted(relevant - hits),
        "false_positives": sorted(hits - relevant),
        "duplicates": sorted(pid for pid in hits if row["hits"].count(pid) > 1),
        "scope_leaks": sorted(pid for pid in hits if passages[pid]["document"] not in case["scope"]),
    }


def aggregate(results):
    totals = {}
    for result in results:
        for name, (correct, count) in result["metrics"].items():
            pair = totals.setdefault(name, [0, 0])
            pair[0] += correct
            pair[1] += count
    return {name: [n, d, round(n / d, 6) if d else None] for name, (n, d) in totals.items()}


def validate_row(row):
    if row["status"] not in ("completed", "no_matches", "failed", "partial", "cancelled"):
        raise ValueError("Invalid run status")
    if not isinstance(row["claims"], list) or not isinstance(row["hits"], list):
        raise ValueError("Expected arrays of hits and claims")
    if row["status"] == "no_matches" and (row["claims"] or row["hits"]):
        raise ValueError("No-match results cannot include claims or hits")
    for claim in row["claims"]:
        if not isinstance(claim["citations"], list):
            raise ValueError("Expected an array of citations")
        for citation in claim["citations"]:
            if type(citation["page"]) is not int or citation["page"] < 1:
                raise ValueError("Expected a positive original page number")


def evaluate(gold, rows, partial):
    cases = {case["id"]: case for case in gold["cases"]}
    modes = {}
    if not rows:
        raise ValueError("No predictions supplied")
    for row in rows:
        validate_row(row)
        mode, key = row["mode"], row["id"]
        if mode not in ("Strict", "Balanced", "Broad") or key not in cases:
            raise ValueError(f"Unknown mode or case: {mode}/{key}")
        results = modes.setdefault(mode, {"cases": {}})["cases"]
        if key in results:
            raise ValueError(f"Duplicate result: {mode}/{key}")
        results[key] = measure(cases[key], row, gold["passages"])
    for mode, report in modes.items():
        results = report["cases"]
        if not partial and results.keys() != cases.keys():
            raise ValueError(f"{mode} requires all 50 cases")
        report["metrics"] = aggregate(results.values())
        report["languages"] = {
            lang: aggregate(r for r in results.values() if r["language"] == lang)
            for lang in ("en", "es")
        }
    return {"partial": partial, "modes": modes}


def demo_rows(gold):
    """Scripted scoring controls only. Never used to estimate model quality."""
    rows = []
    for mode in ("Strict", "Balanced", "Broad"):
        for case in gold["cases"]:
            claims = []
            hits = set()
            for fact, ids in case["facts"].items():
                if mode == "Strict" and case["id"] == "R21":
                    continue
                citations = []
                for pid in ids:
                    hits.add(pid)
                    p = gold["passages"][pid]
                    citations.append({"passage": pid, "document": p["document"], "page": p["page"]})
                claims.append({"section": "finding", "fact": fact, "citations": citations})
            if mode == "Broad" and case["id"] == "R49":
                hits.add("p2")
            status = "completed" if hits else "no_matches"
            if mode == "Broad" and case["id"] == "R50":
                status = "failed"
            rows.append({"mode": mode, "id": case["id"], "status": status,
                         "hits": sorted(hits), "claims": claims})
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--verify", action="store_true")
    source.add_argument("--demo", action="store_true")
    source.add_argument("predictions", type=Path, nargs="?")
    parser.add_argument("--partial", action="store_true")
    args = parser.parse_args()
    try:
        gold = verify()
        if args.verify:
            print(f"Verified {len(gold['cases'])} frozen cases")
            return
        rows = demo_rows(gold) if args.demo else json.loads(
            args.predictions.read_text(encoding="utf-8-sig")
        )
        report = evaluate(gold, rows, args.partial)
        print(json.dumps({"simulated": args.demo, **report}, indent=2))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
