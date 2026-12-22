import hashlib
import itertools
import json
import re
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path


def rows(path):
    with Path(path).open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def normalized(text):
    return re.sub(r"\s+", " ", text).strip()


def load_turns(member):
    path = member.get("turns_file")
    if not path:
        return None

    result = []
    for record in rows(path):
        text = normalized(record.get("text", ""))
        role = record.get("role", "unknown")
        result.append({
            "turn": record.get("turn"),
            "role": role,
            "text": text,
            "key": hashlib.sha256(
                (role + "\0" + text).encode("utf-8")
            ).hexdigest(),
        })
    return result


group_files = sorted(
    Path("reports").glob("conversation-groups-*/groups.jsonl")
)
if not group_files:
    raise SystemExit("No conversation-group report found.")

group_file = group_files[-1]
stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
output = Path("reports") / f"conversation-comparison-{stamp}"
output.mkdir(parents=True, exist_ok=False)

comparisons = []

for group in rows(group_file):
    members = group["members"]
    if len({m["source_family"] for m in members}) < 2:
        continue

    for left, right in itertools.combinations(members, 2):
        if left["source_family"] == right["source_family"]:
            continue

        a = load_turns(left)
        b = load_turns(right)
        comparison = {
            "conversation_key": group["conversation_key"],
            "left": left,
            "right": right,
            "comparison_basis": "recorded_role_and_whitespace_folded_text",
        }

        print("\nGROUP:", group["conversation_key"])
        print(" A:", left["source"])
        print(" B:", right["source"])

        if a is None or b is None:
            comparison["status"] = "requires_document_representation_comparison"
            print(" Structured turns unavailable for one representation.")
            print(" Retained for separate document-level comparison.")
            comparisons.append(comparison)
            continue

        matcher = SequenceMatcher(
            None,
            [t["key"] for t in a],
            [t["key"] for t in b],
            autojunk=False,
        )
        changes = []
        shared = 0

        for operation, a0, a1, b0, b1 in matcher.get_opcodes():
            if operation == "equal":
                shared += a1 - a0
                continue

            changes.append({
                "operation": operation,
                "left_turns": a[a0:a1],
                "right_turns": b[b0:b1],
            })

        identical = not changes
        a_is_prefix = (
            len(a) <= len(b)
            and [t["key"] for t in a] == [t["key"] for t in b[:len(a)]]
        )
        b_is_prefix = (
            len(b) <= len(a)
            and [t["key"] for t in b] == [t["key"] for t in a[:len(b)]]
        )

        if identical:
            classification = "identical_extracted_turn_sequences"
        elif a_is_prefix:
            classification = "left_is_exact_prefix_of_right"
        elif b_is_prefix:
            classification = "right_is_exact_prefix_of_left"
        else:
            classification = "different_sequences_require_review"

        comparison.update({
            "status": "compared",
            "classification": classification,
            "left_turn_count": len(a),
            "right_turn_count": len(b),
            "aligned_identical_turns": shared,
            "changes": changes,
        })
        comparisons.append(comparison)

        print(f" Turns: {len(a)} / {len(b)}; aligned identical: {shared}")
        print(" Result:", classification)

        for change in changes[:4]:
            print(" ", change["operation"])
            for side in ("left_turns", "right_turns"):
                for turn in change[side][:2]:
                    preview = turn["text"][:220]
                    print(
                        f"   {side}: {turn['role']} "
                        f"turn {turn['turn']}: {preview}"
                    )

report = output / "comparisons.json"
report.write_text(
    json.dumps({
        "input_groups": str(group_file),
        "direction_note": (
            "Left and right follow report order, not chronological order. "
            "Insert/delete describe sequence differences, not historical actions."
        ),
        "comparisons": comparisons,
    }, ensure_ascii=False, indent=2) + "\n",
    encoding="utf-8",
)

print("\nSaved:", report)
