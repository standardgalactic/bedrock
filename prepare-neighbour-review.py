import hashlib
import json
from pathlib import Path

ROOT = Path("docs/results/neighbours")
RUNS = {
    "granite": ("8f5a6a712df011c13603015d", "granite-embedding:30m"),
    "minilm": ("90bb0667af068937dfcc0509", "all-minilm:22m"),
}
SEED = "bedrock-neighbour-review-v2"
OUTPUT = Path("reports/neighbour-review-v2")

def rows(path):
    with Path(path).open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]

inventories, results, manifests = {}, {}, {}
for name, (identifier, model) in RUNS.items():
    folder = ROOT / identifier
    manifests[name] = json.loads((folder / "manifest.json").read_text())
    inventories[name] = rows(folder / "passages.jsonl")
    summary = json.loads((folder / "summary.json").read_text())
    results[name] = rows(folder / summary["models"][model]["file"])

assert inventories["granite"] == inventories["minilm"]
inventory = inventories["granite"]

previous_path = Path("reports") / (
    "neighbour-model-comparison-"
    "8f5a6a712df011c13603015d-90bb0667af068937dfcc0509/"
    "blind-review.json"
)
previous = json.loads(previous_path.read_text())
excluded = {case["query"]["id"] for case in previous["cases"]}

eligible = [i for i in range(len(inventory)) if i not in excluded]
selected = sorted(
    eligible,
    key=lambda i: hashlib.sha256(
        (SEED + ":" + inventory[i]["key"]).encode()
    ).hexdigest(),
)[:8]

plan = {
    "seed": SEED,
    "query_ids": selected,
    "excluded_previously_reviewed_queries": sorted(excluded),
    "runs": {name: identifier for name, (identifier, _) in RUNS.items()},
    "selection": "hash-ranked query identities, before inspecting candidate text",
    "ratings": {
        "0": "No supported substantive connection",
        "1": "Broad subject overlap",
        "2": "Specific useful connection",
        "uncertain": "Insufficient evidence",
    },
    "scope": (
        "Full-text relevance review of selected queries from the existing "
        "500-prompt pilot; not a new corpus or factual-accuracy assessment."
    ),
}
plan_path = Path("reviews/neighbour-review-plan-v2.json")
plan_path.parent.mkdir(exist_ok=True)
payload = json.dumps(plan, indent=2) + "\n"
if plan_path.exists() and plan_path.read_text() != payload:
    raise SystemExit("Existing review plan differs.")
plan_path.write_text(payload)

registry = {
    r["source_family"]: r
    for r in rows(manifests["granite"]["registry"])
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
        "source": occurrence["sources"][0],
        "turn": occurrence["turn"],
        "part": occurrence["part"],
        "text": text,
    }

packet, answers = [], []
for number, index in enumerate(selected, 1):
    candidates = []
    for model in ("granite", "minilm"):
        record = results[model][index]
        assert record["id"] == index
        if not record["near"]:
            raise SystemExit("Selected query has no neighbours.")
        candidates.append((model, record["near"][0][0]))

    bit = hashlib.sha256(f"{SEED}:{index}:order".encode()).digest()[0] % 2
    if bit:
        candidates.reverse()

    packet.append({
        "case": number,
        "query": passage(index),
        "candidates": {
            label: passage(neighbour)
            for label, (_, neighbour) in zip(("A", "B"), candidates)
        },
    })
    answers.append({
        "case": number,
        "query_id": index,
        "models": {
            label: model
            for label, (model, _) in zip(("A", "B"), candidates)
        },
        "same_candidate": candidates[0][1] == candidates[1][1],
    })

OUTPUT.mkdir(parents=True, exist_ok=True)
for filename, content in (
    ("blinded-packet.json", {"plan": plan, "cases": packet}),
    ("answer-key.json", answers),
):
    path = OUTPUT / filename
    serialized = json.dumps(content, ensure_ascii=False, indent=2) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") != serialized:
        raise SystemExit("Existing packet differs: " + str(path))
    path.write_text(serialized, encoding="utf-8")

print("Saved plan:", plan_path)
print("Full-text review packet:", OUTPUT / "blinded-packet.json")
print("Separate answer key:", OUTPUT / "answer-key.json")
print("Packet bytes:", (OUTPUT / "blinded-packet.json").stat().st_size)
