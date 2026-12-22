import json
import re
from datetime import datetime, timezone
from pathlib import Path

report_path = sorted(
    Path("reports").glob("gardener-comparison-*/comparison.json")
)[-1]
previous = json.loads(report_path.read_text(encoding="utf-8"))

document_path = Path(previous["flattened_source"]["document_file"])
document = json.loads(document_path.read_text(encoding="utf-8"))
flat = re.sub(r"\s+", "", document["text"])

turn_path = Path(previous["structured_source"]["turns_file"])
with turn_path.open(encoding="utf-8") as stream:
    turns = [json.loads(line) for line in stream if line.strip()]

cursor = 0
results = []

for turn in turns:
    segments = turn.get("body_segments") or [{"text": turn["text"]}]
    text = "\n".join(segment["text"] for segment in segments)
    text = re.sub(r"\s+", "", text)

    if not text:
        status = "empty_turn_not_compared"
    else:
        pieces = []
        for character in text:
            alternatives = {character}
            if ord(character) > 127:
                damaged = character.encode("utf-8").decode("latin1")
                alternatives.add(re.sub(r"\s+", "", damaged))
            pieces.append(
                "(?:" + "|".join(
                    re.escape(value)
                    for value in sorted(alternatives, key=len, reverse=True)
                ) + ")"
            )

        match = re.compile("".join(pieces)).search(flat, cursor)
        if match:
            status = "found_in_sequence"
            cursor = match.end()
        else:
            status = "not_found"
            print(
                f"Unmatched: turn {turn['turn']} | {turn['role']} | "
                + " ".join(text[:160].split())
            )

    results.append({
        "turn": turn["turn"],
        "role": turn["role"],
        "status": status,
    })

summary = {
    "turns": len(results),
    "found_in_sequence": sum(
        r["status"] == "found_in_sequence" for r in results
    ),
    "unmatched": sum(r["status"] == "not_found" for r in results),
}
stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
output = Path("reports") / f"gardener-encoding-comparison-{stamp}"
output.mkdir(parents=True)
target = output / "comparison.json"
target.write_text(
    json.dumps({
        "parent_comparison": str(report_path),
        "comparison_basis": (
            "whitespace_removed; each Unicode character may match itself "
            "or its UTF-8 bytes decoded as Latin-1"
        ),
        "summary": summary,
        "turn_results": results,
        "limitation": (
            "Tests ordered containment, not complete document equality."
        ),
    }, ensure_ascii=False, indent=2) + "\n",
    encoding="utf-8",
)
print(json.dumps(summary, indent=2))
print("Saved:", target)
