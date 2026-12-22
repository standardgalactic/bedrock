import hashlib
import json
from pathlib import Path

ROOT = Path("docs/results/neighbours")
GRANITE = "8f5a6a712df011c13603015d"
MINILM = "90bb0667af068937dfcc0509"

def rows(path):
    with Path(path).open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]

comparison_path = Path("reports") / (
    f"neighbour-model-comparison-{GRANITE}-{MINILM}/comparison.json"
)
comparison = json.loads(comparison_path.read_text())
folder = ROOT / GRANITE
manifest = json.loads((folder / "manifest.json").read_text())
inventory = rows(folder / "passages.jsonl")
registry = {
    r["source_family"]: r for r in rows(manifest["registry"])
}
cache = {}

def passage(index):
    item = inventory[index]
    occurrence = item["occurrences"][0]
    family = occurrence["source_family"]
    if family not in cache:
        record = registry[family]
        path = Path(record["turns_file"])
        assert hashlib.sha256(path.read_bytes()).hexdigest() == (
            record["turns_file_sha256"]
        )
        cache[family] = rows(path)
    turn = next(
        t for t in cache[family] if t["turn"] == occurrence["turn"]
    )
    segments = turn.get("body_segments") or [{
        "part": 1, "text": turn["text"]
    }]
    segment = next(
        s for number, s in enumerate(segments, 1)
        if s.get("part", number) == occurrence["part"]
    )
    text = " ".join(segment["text"].split())
    assert hashlib.sha256(text.encode()).hexdigest() == item["key"]
    return {
        "id": index,
        "source": occurrence["sources"][0],
        "turn": occurrence["turn"],
        "text": text,
    }

disagreements = comparison["disagreements"]
positions = sorted({
    round(i * (len(disagreements)-1) / 4) for i in range(5)
}) if disagreements else []

cases = []
for number, position in enumerate(positions, 1):
    item = disagreements[position]
    candidates = [
        ("granite", item["granite_neighbour"]),
        ("minilm", item["minilm_neighbour"]),
    ]
    bit = hashlib.sha256(
        f"bedrock-blind-v1:{item['query_id']}".encode()
    ).digest()[0] % 2
    if bit:
        candidates.reverse()

    case = {
        "case": number,
        "query": passage(item["query_id"]),
        "candidates": {
            label: {"model": model, **passage(index)}
            for label, (model, index) in zip(("A", "B"), candidates)
        },
    }
    cases.append(case)
    print(f"\nCASE {number}")
    display = [("QUERY", case["query"])] + [
        (label, candidate)
        for label, candidate in case["candidates"].items()
    ]
    for label, record in display:
        text = record["text"]
        print(
            f"\n{label}: {record['source']} | "
            f"turn {record['turn']} | {len(text)} characters"
        )
        print(text[:900])
        if len(text) > 900:
            print("[Opening preview only; complete text saved locally.]")

target = comparison_path.parent / "blind-review.json"
target.write_text(
    json.dumps({
        "comparison": str(comparison_path),
        "selection": "five evenly spaced first-neighbour disagreements",
        "cases": cases,
    }, ensure_ascii=False, indent=2) + "\n",
    encoding="utf-8",
)
print("\nSaved complete passages and model mapping:", target)
