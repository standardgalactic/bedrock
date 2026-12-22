import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path


def rows(path):
    with Path(path).open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def compact(text):
    return re.sub(r"\s+", "", text)


group_files = sorted(
    Path("reports").glob("conversation-groups-*/groups.jsonl")
)
if not group_files:
    raise SystemExit("No conversation-group report found.")

key = "chatgpt:conversation:2f9e31a0-8603-45af-be0f-77ed4e444cd1"
group = next(
    (g for g in rows(group_files[-1]) if g["conversation_key"] == key),
    None,
)
if group is None:
    raise SystemExit("Gardener conversation group not found.")

structured = next(
    (m for m in group["members"]
     if m["source"] == "stack/Gardener of Galaxies.mhtml"),
    None,
)
flattened = next(
    (m for m in group["members"]
     if m["source"] == "stack/sedFG5W2n.mhtml"),
    None,
)
if not structured or not flattened:
    raise SystemExit("Expected source pair not found.")

turn_path = Path(structured["turns_file"])
document_path = Path(flattened["document_file"])
turn_bytes = turn_path.read_bytes()
document_bytes = document_path.read_bytes()
document = json.loads(document_bytes)

if document["source_family"] != flattened["source_family"]:
    raise SystemExit("Recovered document source identity mismatch.")

flat = compact(document["text"])
cursor = 0
results = []
nonempty = 0
ordered = 0

for turn in rows(turn_path):
    if turn["source_family"] != structured["source_family"]:
        raise SystemExit("Structured turn source identity mismatch.")

    segments = turn.get("body_segments") or [{
        "part": 1,
        "text": turn["text"],
    }]
    text = "\n".join(segment["text"] for segment in segments)
    needle = compact(text)

    result = {
        "turn": turn["turn"],
        "role": turn["role"],
        "text_preview": text[:300],
        "comparison_characters": len(needle),
    }

    if not needle:
        result["status"] = "empty_turn_not_compared"
    else:
        nonempty += 1
        position = flat.find(needle, cursor)
        if position >= 0:
            result["status"] = "found_in_sequence"
            result["whitespace_removed_span"] = [
                position, position + len(needle)
            ]
            cursor = position + len(needle)
            ordered += 1
        elif needle in flat:
            result["status"] = "found_only_outside_current_sequence"
        else:
            result["status"] = "not_found_as_complete_turn"

    results.append(result)

summary = {
    "structured_turns": len(results),
    "nonempty_turns": nonempty,
    "complete_turns_found_in_sequence": ordered,
    "all_nonempty_turns_found_in_sequence": (
        nonempty > 0 and ordered == nonempty
    ),
}

stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
output = Path("reports") / f"gardener-comparison-{stamp}"
output.mkdir(parents=True, exist_ok=False)
report = {
    "conversation_key": key,
    "structured_source": structured,
    "flattened_source": flattened,
    "turns_file_sha256": hashlib.sha256(turn_bytes).hexdigest(),
    "document_file_sha256": hashlib.sha256(document_bytes).hexdigest(),
    "comparison_basis": "case_and_punctuation_preserved_whitespace_removed",
    "offset_basis": "whitespace_removed_document_text",
    "limitation": (
        "Ordered containment does not establish full document equality, "
        "absence of extra material, or independent correctness of extraction."
    ),
    "summary": summary,
    "turn_results": results,
}
target = output / "comparison.json"
target.write_text(
    json.dumps(report, ensure_ascii=False, indent=2) + "\n",
    encoding="utf-8",
)

print(json.dumps(summary, indent=2))
for result in results:
    if result["status"] != "found_in_sequence":
        print(
            f"\nTurn {result['turn']} | {result['role']} | "
            f"{result['status']}"
        )
        print(" ".join(result["text_preview"].split()))

print("\nSaved:", target)
