"""Reproduce the release review from recorded, labelled observations offline."""
import hashlib
import json
import re
from .score import ROOT, evaluate, verify

# See RESULTS.md for the source review. Any input or label change requires a new review.
REVIEWED_SHA256 = "d6daf01455c7bcb52a7f820bea18521f87ae3e56c563fefdb49e84bc868c701c"

TARGETS = {
    "direct_recall": 100, "semantic_recall": 95, "retrieval_precision": 90,
    "no_match_accuracy": 100, "document_accuracy": 100, "page_accuracy": 100,
    "factual_accuracy": 95,
}


def assess(rows, *, simulated):
    gold = verify()
    result = evaluate(gold, rows, partial=False)
    for section in ("executive", "finding"):
        subset = [{**row, "claims": [c for c in row["claims"] if c["section"] == section]}
                  for row in rows]
        for mode, data in evaluate(gold, subset, partial=False)["modes"].items():
            result["modes"][mode].setdefault("sections", {})[section] = {
                k: v for k, v in data["metrics"].items()
                if k.startswith("citation_") or k == "factual_accuracy"
            }
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    snapshot = json.dumps([manifest, rows], sort_keys=True).encode()
    blockers = ["simulated"] if simulated else []
    if not simulated and hashlib.sha256(snapshot).hexdigest() != REVIEWED_SHA256:
        blockers.append("independent_review_pending")
    candidate = result["modes"]["Balanced"]
    for key, threshold in TARGETS.items():
        n, d, _ = candidate["metrics"][key]
        if not d or n * 100 < d * threshold:
            blockers.append(key)
    for key, case in candidate["cases"].items():
        if case["scope_leaks"] or case["citation_scope_leaks"]:
            blockers.append(f"{key}:scope")
        if case["status"] not in ("completed", "no_matches"):
            blockers.append(f"{key}:{case['status']}")
    return {**result, "blockers": blockers}


def recorded(name):
    return [json.loads(line) for line in
            (ROOT / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()]


LINK = re.compile(r"\[(Reference|Referencia) (\d+)\]\(#(reference|referencia)-(\d+)\)")


def observations(reports):
    """Transcribe single-page evidence and claim lines for subsequent manual labelling."""
    gold = verify()
    cases = {case["id"]: case for case in gold["cases"]}
    hashes = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    rows = []
    for report in sorted(reports, key=lambda x: (x["mode"], x["id"])):
        case = cases[report["id"]]
        docs = {d["document_id"]: d["filename"] for d in report["scope"]}
        if (sorted(docs.values()) != sorted(case["scope"])
                or report["keyword"] != ", ".join(case["terms"])
                or any(d["content_sha256"] != hashes[d["filename"]] for d in report["scope"])):
            raise ValueError(f"Input mismatch for {case['id']}")
        markdown = report["markdown"] or ""
        refs = {}
        for item in report["evidence"] or []:
            doc = docs[item["document_id"]]
            pid, = [k for k, p in gold["passages"].items() if p["text"] in item["excerpt"]
                    and doc == p["document"] and item["pages"] == [p["page"]]]
            number = item["reference"]
            if number in refs:
                raise ValueError("Duplicate reference")
            refs[number] = pid
        locations = {}
        for num, filename, finding, doc_id, page in re.findall(
                r"### (?:Reference|Referencia) (\d+)\n\n    (.+)\n\n"
                r"(?:Finding|Hallazgo) (\d+) · PDF #(\d+) · (?:Page|Página) (\d+)", markdown):
            document = filename if docs.get(int(doc_id)) == filename else "unknown"
            locations[int(num)] = dict(passage=refs.get(int(finding), "unknown"),
                                       document=document, page=int(page))
        claims = []
        section = None
        for line in markdown.splitlines():
            if line.startswith("## "):
                section = None
                if line in ("## Executive summary", "## Resumen ejecutivo"):
                    section = "executive"
                elif line.startswith(("## Matching excerpts", "## Fragmentos encontrados")):
                    section = "finding"
            if not section or not line or line.startswith((" ", "#")):
                continue
            if line in ("No verified claim.", "No verified claims.",
                        "Sin afirmación verificada.", "Sin afirmaciones verificadas."):
                continue
            citations = []
            for label, num, anchor, target in LINK.findall(line):
                ref = int(target) if num == target and label.lower() == anchor else -1
                citations.append(locations.get(ref, dict(passage="unknown", document="unknown", page=1)))
            claims.append(dict(section=section, text=LINK.sub("", line).strip(),
                               fact=None, citations=citations))
        if markdown.count("](#ref") != sum(len(c["citations"]) for c in claims):
            raise ValueError("Unparsed reference")
        rows.append(dict(mode=report["mode"], id=case["id"], status=report["status"],
                         hits=list(refs.values()), claims=claims))
    return rows


if __name__ == "__main__":
    print(json.dumps({name: assess(recorded(name), simulated=name == "simulated")
                      for name in ("simulated", "balanced-live")}, indent=2))
