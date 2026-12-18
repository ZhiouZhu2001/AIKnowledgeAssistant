import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

from pypdf import PdfReader

ROOT = Path("evaluation/research")


def run(*args):
    return subprocess.run(
        [sys.executable, str(ROOT / "score.py"), *args],
        capture_output=True, text=True, encoding="utf-8",
    )


def test_frozen_corpus_has_50_cases_and_traceable_passages():
    result = run("--verify")
    assert result.returncode == 0, result.stderr
    gold = json.loads((ROOT / "gold.json").read_text(encoding="utf-8"))
    assert Counter(row["family"] for row in gold["cases"]) == {
        "english": 10, "spanish": 10, "cross": 10, "semantic": 10, "multi": 5, "empty": 5,
    }
    assert len({row["id"] for row in gold["cases"]}) == 50
    for passage in gold["passages"].values():
        page = PdfReader(ROOT / passage["document"]).pages[passage["page"] - 1]
        assert passage["text"] in page.extract_text()
    for case in gold["cases"]:
        assert bool(case["facts"]) == (case["family"] != "empty")
        relevant = {pid for ids in case["facts"].values() for pid in ids}
        literal = {
            pid for pid, p in gold["passages"].items()
            if p["document"] in case["scope"]
            and any(term.casefold() in p["text"].casefold() for term in case["terms"])
        }
        assert literal == set(case["literal"]) <= relevant
        assert case["facts"].keys() <= gold["facts"].keys()
        for pid in relevant:
            assert gold["passages"][pid]["document"] in case["scope"]


def score(tmp_path, *rows):
    source = tmp_path / "predictions.json"
    source.write_text(json.dumps(rows), encoding="utf-8")
    result = run(str(source), "--partial")
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)["modes"]


def row(case, hits, mode="Balanced", **extra):
    return {"id": case, "mode": mode, "hits": hits, "status": "completed",
            "claims": [], **extra}


def test_retrieval_separates_modes_languages_and_distinct_passages(tmp_path):
    modes = score(tmp_path,
        row("R01", ["p1", "p1", "p21", "p2"]),
        row("R21", []),
        row("R21", ["p1"], "Broad"),
    )
    result = modes["Balanced"]
    assert result["metrics"]["direct_recall"] == [1, 1, 1.0]
    assert result["metrics"]["retrieval_precision"] == [1, 3, 0.333333]
    assert result["languages"]["es"]["semantic_recall"] == [0, 1, 0.0]
    assert result["languages"]["en"]["semantic_recall"] == [0, 0, None]
    assert result["cases"]["R01"]["duplicates"] == ["p1"]
    assert result["cases"]["R01"]["scope_leaks"] == ["p21"]
    assert result["cases"]["R01"]["false_positives"] == ["p2", "p21"]
    assert result["cases"]["R21"]["missed"] == ["p1"]
    assert modes["Broad"]["metrics"]["semantic_recall"] == [1, 1, 1.0]


def cite(pid, document="travel.pdf", page=1):
    return {"passage": pid, "document": document, "page": page}


def claim(fact, *citations, section="finding"):
    return {"fact": fact, "section": section, "citations": citations}


def test_citation_location_support_and_truth_are_independent(tmp_path):
    claims = [
        claim("f1", cite("p1"), cite("p2", page=2), section="executive"),
        claim("f1", cite("p1", page=3)),
        claim("f1", cite("p1", "exceptions.pdf")),
        claim(None, cite("p1")),
    ]
    report = score(tmp_path, row("R01", ["p1", "p2"], claims=claims))["Balanced"]
    metrics = report["metrics"]
    assert metrics["document_accuracy"] == [4, 5, 0.8]
    assert metrics["page_accuracy"] == [4, 5, 0.8]
    assert metrics["citation_precision"] == [1, 5, 0.2]
    assert metrics["citation_recall"] == [1, 4, 0.25]
    assert metrics["factual_accuracy"] == [3, 4, 0.75]
    case = report["cases"]["R01"]
    assert case["unsupported_claims"] == [2, 3, 4]
    assert case["citation_scope_leaks"] == ["exceptions.pdf"]
    assert case["citation_errors"][0]["reason"] == "irrelevant"


def test_demo_compares_all_modes_without_treating_errors_as_empty_results():
    result = run("--demo")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["simulated"] is True
    assert set(report["modes"]) == {"Strict", "Balanced", "Broad"}
    strict, balanced, broad = (report["modes"][m] for m in ("Strict", "Balanced", "Broad"))
    assert all(len(mode["cases"]) == 50 for mode in (strict, balanced, broad))
    assert strict["metrics"]["semantic_recall"][0:2] == [20, 21]
    assert balanced["metrics"]["direct_recall"] == [29, 29, 1.0]
    assert balanced["metrics"]["no_match_accuracy"] == [5, 5, 1.0]
    assert broad["metrics"]["no_match_accuracy"] == [3, 5, 0.6]
    assert broad["cases"]["R50"]["status"] == "failed"
    assert broad["metrics"]["retrieval_precision"][:2] == [50, 51]


def test_rejects_missing_duplicate_or_malformed_results(tmp_path):
    source = tmp_path / "input.json"
    valid = row("R01", ["p1"])
    for rows, args in [
        ([valid], []),
        ([valid, valid], ["--partial"]),
        ([row("R01", ["p1"], status="no_matches")], ["--partial"]),
        ([row("R01", ["p1"], claims=[claim("f1", cite("p1", page=True))])], ["--partial"]),
    ]:
        source.write_text(json.dumps(rows), encoding="utf-8")
        assert run(str(source), *args).returncode != 0


def test_rejects_changed_rules_or_annotations(tmp_path):
    import shutil

    copy = tmp_path / "research"
    shutil.copytree(ROOT, copy)
    for name in ("gold.json", "rules.md"):
        path = copy / name
        original = path.read_bytes()
        path.write_bytes(original + b" ")
        result = subprocess.run([sys.executable, str(copy / "score.py"), "--verify"],
                                capture_output=True, text=True)
        assert result.returncode != 0 and name in result.stderr
        path.write_bytes(original)


def test_live_budget_reserves_cost_before_sending_and_counts_unknown_usage():
    import pytest
    from evaluation.research.live import Budget, BudgetStop

    budget = Budget(20_000)
    budget.reserve("gpt-5.4-mini", 1000, 2048)
    with pytest.raises(BudgetStop):
        budget.reserve("gpt-5.4-mini", 1000, 2048)
    with pytest.raises(BudgetStop):
        budget.reserve("unknown", 1, 0)
    other = Budget(20_000)
    reserved = other.reserve("gpt-5.4-mini", 1000, 2048)
    other.settle(reserved, "gpt-5.4-mini", 100, 25)
    assert other.measured == 188
    assert other.reserve("text-embedding-3-small", 100, 0) >= 2


def test_live_transport_blocks_uncapped_calls_and_accounts_for_input():
    import httpx
    import pytest
    from evaluation.research.live import Budget, BudgetStop, MeteredClient

    def reply(request):
        return httpx.Response(200, json={"usage": {"prompt_tokens": 100, "completion_tokens": 20}})

    meter = Budget(2_000_000)
    with MeteredClient(meter, transport=httpx.MockTransport(reply)) as client:
        endpoint = "https://api.openai.com/v1/chat/completions"
        client.post(endpoint, json={"model": "gpt-5.4-mini", "max_completion_tokens": 2048})
        assert meter.measured == 165
        with pytest.raises(BudgetStop):
            client.post(endpoint, json={"model": "gpt-5.4-mini"})
        assert meter.measured == 165


def test_release_separates_sections_and_blocks_bad_locations_and_simulation():
    from evaluation.research.release import assess
    from evaluation.research.score import demo_rows, verify

    rows = [row for row in demo_rows(verify()) if row["mode"] == "Balanced"]
    assert "simulated" in assess(rows, simulated=True)["blockers"]
    claim = rows[0]["claims"][0]
    claim["section"] = "executive"
    claim["citations"][0]["page"] += 1
    result = assess(rows, simulated=False)
    assert "page_accuracy" in result["blockers"]
    assert "independent_review_pending" in result["blockers"]
    sections = result["modes"]["Balanced"]["sections"]
    assert sections["executive"]["citation_recall"][:2] == [0, 1]
    assert sections["finding"]["citation_precision"][2] == 1


def test_empty_finding_is_a_hit_but_not_an_uncited_claim():
    from evaluation.research.release import observations
    from evaluation.research.score import verify

    case = verify()["cases"][0]
    hashes = json.loads((ROOT / "manifest.json").read_text())
    report = dict(id="R01", mode="Balanced", keyword="Hotel allowance", status="completed",
                  scope=[dict(document_id=i, filename=name, content_sha256=hashes[name])
                         for i, name in enumerate(case["scope"])],
                  evidence=[dict(document_id=case["scope"].index("travel.pdf"), pages=[1],
                                 reference=1, excerpt="The hotel allowance is 140 euros per night.")],
                  markdown="## Matching excerpts (1)\nNo verified claim.\nAn uncited assertion.")
    row, = observations([report])
    assert row["hits"] == ["p1"]
    assert [c["text"] for c in row["claims"]] == ["An uncited assertion."]


def test_source_review_applies_only_to_the_verified_snapshot():
    from evaluation.research.release import assess, recorded

    rows = recorded("balanced-live")
    result = assess(rows, simulated=False)
    assert result["blockers"] == []
    data = result["modes"]["Balanced"]
    assert data["metrics"]["factual_accuracy"][:2] == [98, 102]
    assert data["cases"]["R25"]["inaccurate_claims"] == [1, 2]
    assert data["cases"]["R08"]["inaccurate_claims"] == [2, 4]
    assert "simulated" in assess(rows, simulated=True)["blockers"]
    rows[0]["claims"][0]["text"] += " Changed."
    assert "independent_review_pending" in assess(rows, simulated=False)["blockers"]
