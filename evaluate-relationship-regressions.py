import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

OLD = Path("reports/semantic-pilot-v2-20261221T215000097477Z")
NEW = Path("reports/semantic-pilot-v3-20261221T220132298778Z")
LEDGER = Path("reviews/relationship-ledger.jsonl")

def load(path):
    return json.loads(path.read_text(encoding="utf-8"))

def rows(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]

def passage_key(record):
    text = record.get("quotation", record.get("text"))
    if text is None:
        raise ValueError("Passage has no quotation")
    return (
        record["source_family"],
        record.get("recorded_role", record.get("role")),
        record["turn"],
        record["part"],
        hashlib.sha256(text.encode("utf-8")).hexdigest(),
    )

def query_map(folder):
    records = load(folder / "passage-neighbour-review.json")["results"]
    result = {}
    for record in records:
        key = passage_key(record["probe"])
        if key in result:
            raise ValueError("Duplicate probe identity")
        result[key] = record
    return result

old_queries = query_map(OLD)
new_queries = query_map(NEW)
excluded = {
    passage_key(record): record
    for record in load(NEW / "sampling-exclusions.json")
}
reviews = [
    event for event in rows(LEDGER)
    if event["event_type"] == "relationship_review"
    and event["review_status"] in {"provisional", "accepted"}
]
if len({r["event_id"] for r in reviews}) != len(reviews):
    raise SystemExit("Duplicate review event IDs")

def locate(query, method, target):
    hits = query["methods"].get(method)
    if hits is None:
        return {"available": False}
    exact = next(
        (rank for rank, hit in enumerate(hits, 1)
         if passage_key(hit) == passage_key(target)),
        None
    )
    document = next(
        (rank for rank, hit in enumerate(hits, 1)
         if hit["source_family"] == target["source_family"]),
        None
    )
    return {
        "available": True,
        "exact_passage_rank": exact,
        "same_document_rank": document,
        "saved_hit_count": len(hits),
    }

results = []
for event in reviews:
    query_key = passage_key(event["source"])
    if query_key not in old_queries or query_key not in new_queries:
        raise SystemExit("Reviewed probe missing from a comparison run")

    removal = excluded.get(passage_key(event["target"]))
    for method in ("raw", "centred"):
        before = locate(old_queries[query_key], method, event["target"])
        after = locate(new_queries[query_key], method, event["target"])
        record = {
            "review_event_id": event["event_id"],
            "review_status": event["review_status"],
            "relation": event["relation"],
            "scope": event["scope"],
            "source_title": event["source"]["title"],
            "target_title": event["target"]["title"],
            "method": method,
            "before": before,
            "after": after,
            "candidate_excluded": removal is not None,
            "exclusion_reason": removal["reason"] if removal else None,
        }
        results.append(record)

        def display(position):
            rank = position.get("exact_passage_rank")
            if rank is not None:
                return str(rank)
            document_rank = position.get("same_document_rank")
            if document_rank is not None:
                return f"other excerpt from document at {document_rank}"
            return "not in saved top five"

        after_text = (
            "excluded: " + removal["reason"]
            if removal else display(after)
        )
        print(
            f'{event["relation"]} | {method} | '
            f'{display(before)} -> {after_text}'
        )
        print(" ", event["source"]["title"], "->", event["target"]["title"])

summary = {}
for method in ("raw", "centred"):
    subset = [r for r in results if r["method"] == method]
    negatives = [
        r for r in subset if r["relation"] == "unsupported_association"
    ]
    connections = [
        r for r in subset if r["relation"] != "unsupported_association"
    ]
    summary[method] = {
        "reviewed_unsupported_pairs": len(negatives),
        "unsupported_exact_excerpts_in_top5_before": sum(
            r["before"].get("exact_passage_rank") is not None
            for r in negatives
        ),
        "unsupported_exact_excerpts_in_top5_after": sum(
            r["after"].get("exact_passage_rank") is not None
            for r in negatives
        ),
        "unsupported_candidates_excluded": sum(
            r["candidate_excluded"] for r in negatives
        ),
        "other_reviewed_connections": len(connections),
        "connection_exact_excerpts_in_top5_before": sum(
            r["before"].get("exact_passage_rank") is not None
            for r in connections
        ),
        "connection_exact_excerpts_in_top5_after": sum(
            r["after"].get("exact_passage_rank") is not None
            for r in connections
        ),
    }

stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
out = Path("reports") / f"relationship-regression-{stamp}"
out.mkdir(parents=True, exist_ok=False)
report = {
    "purpose": "development_regression_check_not_held_out_accuracy",
    "ledger": str(LEDGER),
    "ledger_sha256": hashlib.sha256(LEDGER.read_bytes()).hexdigest(),
    "before_run": str(OLD),
    "after_run": str(NEW),
    "centred_comparison": "candidate filtering plus refitted passage mean",
    "new_inference_calls": 0,
    "summary": summary,
    "results": results,
}
(out / "results.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
)
print("\nSUMMARY")
print(json.dumps(summary, indent=2))
print(f"\nSaved: {out}")
