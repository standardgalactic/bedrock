import json
import re
from datetime import datetime, timezone
from pathlib import Path

reports = sorted(
    Path("reports").glob("gardener-comparison-*/comparison.json")
)
previous = json.loads(reports[-1].read_text(encoding="utf-8"))

document_path = Path(previous["flattened_source"]["document_file"])
document = json.loads(document_path.read_text(encoding="utf-8"))
original = document["text"]

# Preserve a map back to original text while ignoring whitespace.
positions = [i for i, character in enumerate(original)
             if not character.isspace()]
flat = "".join(original[i] for i in positions)

turn_path = Path(previous["structured_source"]["turns_file"])
with turn_path.open(encoding="utf-8") as stream:
    turns = [json.loads(line) for line in stream if line.strip()]

cursor = 0
original_cursor = 0
gaps = []

for turn in turns:
    segments = turn.get("body_segments") or [{"text": turn["text"]}]
    text = re.sub(
        r"\s+", "", "\n".join(segment["text"] for segment in segments)
    )
    if not text:
        continue

    pieces = []
    for character in text:
        alternatives = {character}
        if ord(character) > 127:
            alternatives.add(re.sub(
                r"\s+", "",
                character.encode("utf-8").decode("latin1")
            ))
        pieces.append(
            "(?:" + "|".join(
                re.escape(value)
                for value in sorted(alternatives, key=len, reverse=True)
            ) + ")"
        )

    match = re.compile("".join(pieces)).search(flat, cursor)
    if match is None:
        raise SystemExit(
            f"Turn {turn['turn']} no longer matches; no report written."
        )

    start = positions[match.start()]
    end = positions[match.end() - 1] + 1
    gap = original[original_cursor:start]
    if gap.strip():
        gaps.append({
            "before_turn": turn["turn"],
            "original_text_span": [original_cursor, start],
            "text": gap,
        })
    cursor = match.end()
    original_cursor = end

tail = original[original_cursor:]
if tail.strip():
    gaps.append({
        "before_turn": None,
        "original_text_span": [original_cursor, len(original)],
        "text": tail,
    })

stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
output = Path("reports") / f"gardener-residue-{stamp}"
output.mkdir(parents=True)
target = output / "residue.json"
target.write_text(
    json.dumps({
        "parent_comparison": str(reports[-1]),
        "document_file": str(document_path),
        "gap_count": len(gaps),
        "gaps": gaps,
    }, ensure_ascii=False, indent=2) + "\n",
    encoding="utf-8",
)

for number, gap in enumerate(gaps, 1):
    location = (
        f"before turn {gap['before_turn']}"
        if gap["before_turn"] is not None else "after final turn"
    )
    print(f"\nGAP {number} | {location} | {len(gap['text'])} characters")
    print(repr(gap["text"][:1200]))

print("\nSaved:", target)
