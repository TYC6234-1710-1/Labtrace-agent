import argparse
import json
from collections import Counter
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from .agent import ask
from .graph import extract_edges
from .model import ChatModel
from .profiles import PROFILES
from .store import Store

DEMO = Path(__file__).parent / "demo"


def evaluate(store, project, cases, graph, model):
    records = []
    for case in cases:
        history = []
        if prompt := case.get("before"):
            initial = ask(store, project, prompt, [], graph=graph, model=model)
            history = [{"question": prompt, "response": initial}]
        started = perf_counter()
        result = ask(store, project, case["question"], history, graph=graph, model=model)
        elapsed = round((perf_counter() - started) * 1000, 2)
        expected_status = case.get("status", "answered")
        status_ok = result["status"] == expected_status
        content_ok = all(term.casefold() in result["answer"].casefold() for term in case["expect"])
        citations = result["citations"]
        sources_ok = all(any(name in source["filename"] for source in citations) for name in case["sources"])
        relevant_citations = sum(any(name in source["filename"] for name in case["sources"]) for source in citations)
        source_ids = {source["id"] for source in citations}
        citation_integrity = all(
            claim["evidence_ids"] and set(claim["evidence_ids"]) <= source_ids for claim in result["claims"]
        )
        abstained = not result["claims"] and not citations
        supported_abstention = expected_status != "insufficient" or abstained
        records.append({
            "id": case["id"], "group": case["group"], "question": case["question"],
            "before": case.get("before"), "expected": case["expect"], "expected_sources": case["sources"],
            "expected_status": expected_status, "status": result["status"], "mode": result["mode"],
            "answer": result["answer"], "citations": citations, "trace": result["trace"],
            "content_ok": status_ok and content_ok, "expected_sources_present": sources_ok and supported_abstention,
            "citation_integrity": citation_integrity, "relevant_citations": relevant_citations,
            "passed": status_ok and content_ok and sources_ok and citation_integrity and supported_abstention,
            "false_answer_on_unanswerable": expected_status == "insufficient" and not abstained,
            "tool_calls": sum(step["tool"] in {"search", "graph", "read_evidence"} for step in result["trace"]),
            "latency_ms": elapsed,
        })
    total = len(records)
    citation_count = sum(len(row["citations"]) for row in records)
    return {
        "summary": {
            "cases": total, "passed": sum(row["passed"] for row in records),
            "content_ok": sum(row["content_ok"] for row in records),
            "expected_sources_present": sum(row["expected_sources_present"] for row in records),
            "citation_integrity": sum(row["citation_integrity"] for row in records),
            "citation_document_precision": round(
                sum(row["relevant_citations"] for row in records) / max(1, citation_count), 3
            ),
            "false_answers_on_unanswerable": sum(row["false_answer_on_unanswerable"] for row in records),
            "median_latency_ms": round(median(row["latency_ms"] for row in records), 2),
            "mean_tool_calls": round(sum(row["tool_calls"] for row in records) / total, 2),
            "response_modes": dict(Counter(row["mode"] for row in records)),
            "passed_by_group": dict(Counter(row["group"] for row in records if row["passed"])),
        },
        "records": records,
    }


def main():
    parser = argparse.ArgumentParser(description="Run the 30-case LabTrace retrieval benchmark.")
    parser.add_argument("--output", type=Path, default=Path("reports/benchmark.json"))
    parser.add_argument("--model", action="store_true", help="Use the same configured model in both variants.")
    options = parser.parse_args()
    model = ChatModel.from_env() if options.model else None
    if options.model and not model:
        parser.error("--model requires LABTRACE_MODEL_URL and LABTRACE_MODEL")
    cases = json.loads((DEMO / "cases.json").read_text(encoding="utf-8"))
    with TemporaryDirectory() as scratch:
        store = Store(Path(scratch) / "benchmark.sqlite3")
        project = store.create_project("Benchmark", "research")["id"]
        for path in sorted((DEMO / "research").glob("*.md")):
            store.import_document(project, path.name, path.read_bytes(),
                                  lambda passages: extract_edges(passages, PROFILES["research"]))
        results = {name: evaluate(store, project, cases, graph, model)
                   for name, graph in (("retrieval", False), ("retrieval_graph", True))}
    options.output.parent.mkdir(parents=True, exist_ok=True)
    options.output.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value["summary"] for key, value in results.items()}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
