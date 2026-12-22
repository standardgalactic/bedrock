import hashlib
import json
from collections import Counter
from pathlib import Path

ROOT = Path("docs/results/neighbours")
RUNS = {
    "granite": ("8f5a6a712df011c13603015d", "granite-embedding:30m"),
    "minilm": ("90bb0667af068937dfcc0509", "all-minilm:22m"),
    "nomic": ("f99a045a19626e34c1c159d4", "nomic-embed-text:latest"),
}

def rows(path):
    with Path(path).open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]

loaded = {}
baseline = None
for name, (identifier, model) in RUNS.items():
    folder = ROOT / identifier
    manifest = json.loads((folder / "manifest.json").read_text())
    inventory = rows(folder / "passages.jsonl")
    summary = json.loads((folder / "summary.json").read_text())
    metadata = summary["models"][model]
    if "error" in metadata:
        raise SystemExit(metadata["error"])
    results = rows(folder / metadata["file"])

    if baseline is None:
        baseline = (manifest, inventory)
    else:
        assert inventory == baseline[1], "Passage inventories differ"
        for key in (
            "registry_sha256", "groups_sha256", "max_chars",
            "chunk_bytes", "batch", "k", "deduplication",
            "pooling", "selection", "exclusion",
        ):
            assert manifest[key] == baseline[0][key], key

    assert len(results) == len(inventory)
    groups = [
        {o["group"] for o in item["occurrences"]}
        for item in inventory
    ]
    for index, record in enumerate(results):
        assert record["id"] == index
        seen = set()
        previous = float("inf")
        for neighbour, score in record["near"]:
            assert 0 <= neighbour < len(inventory)
            assert neighbour not in seen
            assert not groups[index] & groups[neighbour]
            assert -1.00001 <= score <= 1.00001
            assert score <= previous
            seen.add(neighbour)
            previous = score

    loaded[name] = results
    first = Counter(
        r["near"][0][0] for r in results if r["near"]
    )
    top10 = Counter(i for r in results for i, score in r["near"])
    print(
        f"{name}: seconds={metadata['seconds_including_cache_reads']}, "
        f"max_first={max(first.values(), default=0)}, "
        f"max_top10={max(top10.values(), default=0)}"
    )

manifest, inventory = baseline
plan = json.loads(
    Path("reviews/neighbour-review-plan-v2.json").read_text()
)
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
        "source": occurrence["sources"][0],
        "turn": occurrence["turn"],
        "part": occurrence["part"],
        "text": text,
    }

cases, answers = [], []
for number, index in enumerate(plan["query_ids"], 1):
    names = sorted(
        RUNS,
        key=lambda name: hashlib.sha256(
            f"bedrock-three-model-v1:{index}:{name}".encode()
        ).hexdigest(),
    )
    candidates, mapping = {}, {}
    for label, name in zip(("A", "B", "C"), names):
        near = loaded[name][index]["near"]
        if not near:
            raise SystemExit("Selected query has no neighbour.")
        candidates[label] = passage(near[0][0])
        mapping[label] = name
    cases.append({
        "case": number,
        "query": passage(index),
        "candidates": candidates,
    })
    answers.append({"case": number, "models": mapping})

output = Path("reports/three-model-review-v1")
output.mkdir(parents=True, exist_ok=True)
files = {
    "blinded-packet.json": {
        "plan": plan,
        "note": (
            "Same previously reviewed queries; candidate identities shuffled. "
            "Earlier passages may be recognizable. Not a fresh held-out test."
        ),
        "cases": cases,
    },
    "answer-key.json": answers,
}
for filename, value in files.items():
    path = output / filename
    payload = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") != payload:
        raise SystemExit("Existing file differs: " + str(path))
    path.write_text(payload, encoding="utf-8")

print("Inventories and structural checks passed.")
print("Review packet:", output / "blinded-packet.json")
print("Keep separate:", output / "answer-key.json")
