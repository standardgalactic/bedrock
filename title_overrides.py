import json
from pathlib import Path

def apply_title_overrides(records, ledger=Path("reviews/title-overrides.jsonl")):
    decisions = {}
    if ledger.exists():
        with ledger.open(encoding="utf-8") as stream:
            for line in stream:
                if not line.strip():
                    continue
                event = json.loads(line)
                if event.get("decision") == "accepted":
                    decisions[event["source"]] = event

    available = {r["source"]: r for r in records}
    for source, event in decisions.items():
        if source not in available:
            raise ValueError("Override source absent from catalogue: " + source)
        if available[source]["source_family"] != event["source_family"]:
            raise ValueError("Source changed since title review: " + source)

    for record in records:
        record["display_title"] = record["working_title"]
        record["display_title_basis"] = "original_filename"
        event = decisions.get(record["source"])
        if event:
            record["display_title"] = event["display_title"]
            record["display_title_basis"] = "reviewed_internal_title"
            record["display_title_event_id"] = event["event_id"]
    return records
