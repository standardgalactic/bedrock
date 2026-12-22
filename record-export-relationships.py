import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

reports = sorted(
    Path("reports").glob("conversation-comparison-*/comparisons.json")
)
if not reports:
    raise SystemExit("No comparison report found.")

report_path = reports[-1]
report_bytes = report_path.read_bytes()
report = json.loads(report_bytes)
report_sha256 = hashlib.sha256(report_bytes).hexdigest()

ledger = Path("reviews/export-relationships.jsonl")
ledger.parent.mkdir(parents=True, exist_ok=True)

existing = set()
if ledger.exists():
    with ledger.open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                existing.add(json.loads(line)["event_id"])

events = []

for comparison in report["comparisons"]:
    left = comparison["left"]
    right = comparison["right"]
    classification = comparison.get("classification")

    if classification == "identical_extracted_turn_sequences":
        relation = "identical_extracted_turn_sequences"
        status = "verified_by_recorded_comparison"
        detail = {
            "identical_turns": comparison["aligned_identical_turns"],
            "comparison_basis": comparison["comparison_basis"],
        }

    elif classification in (
        "left_is_exact_prefix_of_right",
        "right_is_exact_prefix_of_left",
    ):
        relation = "exact_turn_prefix"
        status = "verified_by_recorded_comparison"
        shorter, longer = (
            (left, right)
            if classification == "left_is_exact_prefix_of_right"
            else (right, left)
        )
        detail = {
            "shorter_source": shorter["source"],
            "longer_source": longer["source"],
            "shared_prefix_turns": comparison["aligned_identical_turns"],
            "additional_turns": abs(
                comparison["left_turn_count"]
                - comparison["right_turn_count"]
            ),
            "comparison_basis": comparison["comparison_basis"],
        }

    elif {left["source"], right["source"]} == {
        "stack/Clickbait is Abstraction.mhtml",
        "stack/El clickbait es abstracción.mhtml",
    }:
        relation = "candidate_translation"
        status = "requires_full_text_review"
        detail = {
            "basis": (
                "Shared provider conversation identifier, equal turn counts, "
                "and corresponding English and Spanish opening excerpts."
            ),
            "limitation": (
                "Full translation correspondence and translation mechanism "
                "have not been established."
            ),
        }

    else:
        continue

    event = {
        "event_type": "export_relationship",
        "scope": "specified_export_pair",
        "conversation_key": comparison["conversation_key"],
        "relation": relation,
        "status": status,
        "left": {
            "source": left["source"],
            "source_family": left["source_family"],
            "snapshot_date": left.get("snapshot_date"),
        },
        "right": {
            "source": right["source"],
            "source_family": right["source_family"],
            "snapshot_date": right.get("snapshot_date"),
        },
        "detail": detail,
        "evidence_report": str(report_path),
        "evidence_report_sha256": report_sha256,
    }

    canonical = json.dumps(
        event, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    event["event_id"] = hashlib.sha256(
        canonical.encode("utf-8")
    ).hexdigest()

    if event["event_id"] in existing:
        continue

    event["recorded_at"] = datetime.now(timezone.utc).isoformat()
    events.append(event)
    existing.add(event["event_id"])

with ledger.open("a", encoding="utf-8") as stream:
    for event in events:
        stream.write(json.dumps(event, ensure_ascii=False) + "\n")
        print(
            event["relation"],
            "|",
            event["left"]["source"],
            "->",
            event["right"]["source"],
        )

print(f"\nAdded: {len(events)}")
print("Ledger:", ledger)
