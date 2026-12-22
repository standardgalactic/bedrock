import json
from collections import Counter
from pathlib import Path

ROOT = Path("docs/results/neighbours")
RUNS = {
    "granite-embedding:30m": "8f5a6a712df011c13603015d",
    "all-minilm:22m": "90bb0667af068937dfcc0509",
    "nomic-embed-text:latest": "f99a045a19626e34c1c159d4",
    "granite-embedding:278m": "458afbdda3b4086a47f0d126",
    "embeddinggemma:300m": "458afbdda3b4086a47f0d126",
    "nomic-embed-text-v2-moe:latest": "458afbdda3b4086a47f0d126",
}

def rows(path):
    with Path(path).open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]

baseline = None
statistics = []

for model, identifier in RUNS.items():
    folder = ROOT / identifier
    manifest = json.loads((folder / "manifest.json").read_text())
    inventory = rows(folder / "passages.jsonl")
    summary = json.loads((folder / "summary.json").read_text())
    metadata = summary["models"][model]

    if "error" in metadata:
        print(f"\nFAILED: {model}: {metadata['error']}")
        statistics.append({"model": model, "error": metadata["error"]})
        continue

    if baseline is None:
        baseline = (manifest, inventory)
    else:
        assert inventory == baseline[1], "Passage inventory differs"
        for key in (
            "registry_sha256", "groups_sha256", "max_chars",
            "chunk_bytes", "batch", "k", "deduplication",
            "pooling", "selection", "exclusion",
        ):
            assert manifest[key] == baseline[0][key], key

    results = rows(folder / metadata["file"])
    assert len(results) == len(inventory)
    groups = [
        {o["group"] for o in item["occurrences"]}
        for item in inventory
    ]
    first, top10 = Counter(), Counter()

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
            top10[neighbour] += 1
        if record["near"]:
            first[record["near"][0][0]] += 1

    result = {
        "model": model,
        "run": identifier,
        "dimensions": metadata["dimensions"],
        "seconds": metadata["seconds_including_cache_reads"],
        "maximum_first_frequency": max(first.values(), default=0),
        "maximum_top10_frequency": max(top10.values(), default=0),
        "most_frequent_first": first.most_common(5),
    }
    statistics.append(result)
    print("\n" + model)
    print(json.dumps(result, indent=2))
    for index, count in first.most_common(3):
        occurrence = inventory[index]["occurrences"][0]
        print(
            f"  {index}: first={count}, top10={top10[index]} | "
            f"{occurrence['sources'][0]} | turn {occurrence['turn']}"
        )

output = Path("reports/six-model-neighbour-summary")
output.mkdir(parents=True, exist_ok=True)
target = output / "summary.json"
target.write_text(
    json.dumps({
        "models": statistics,
        "note": (
            "Timings include model execution, loading, cache reads where "
            "applicable, and neighbour computation. Concentration does not "
            "measure relevance. Model prefixes differ as recorded in manifests."
        ),
    }, indent=2) + "\n",
    encoding="utf-8",
)
print("\nSuccessful model outputs passed structural checks.")
print("Saved:", target)
