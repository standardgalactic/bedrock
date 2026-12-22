import json
from collections import Counter
from pathlib import Path

ROOT = Path("docs/results/neighbours")
RUNS = [
    ("granite-embedding:30m", "8f5a6a712df011c13603015d"),
    ("all-minilm:22m", "90bb0667af068937dfcc0509"),
]

def rows(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]

loaded = []
for model, identifier in RUNS:
    folder = ROOT / identifier
    manifest = json.loads((folder / "manifest.json").read_text())
    inventory = rows(folder / "passages.jsonl")
    summary = json.loads((folder / "summary.json").read_text())
    metadata = summary["models"][model]
    if "error" in metadata:
        raise SystemExit(metadata["error"])
    results = rows(folder / metadata["file"])
    assert len(results) == len(inventory)
    assert [r["id"] for r in results] == list(range(len(inventory)))

    groups = [
        {o["group"] for o in passage["occurrences"]}
        for passage in inventory
    ]
    for record in results:
        seen = set()
        previous = float("inf")
        for neighbour, score in record["near"]:
            assert 0 <= neighbour < len(inventory)
            assert neighbour not in seen
            assert not groups[record["id"]] & groups[neighbour]
            assert -1.00001 <= score <= 1.00001
            assert score <= previous
            previous = score
            seen.add(neighbour)

    loaded.append((manifest, inventory, metadata, results))

a, b = loaded
assert a[1] == b[1], "Passage inventories differ"
for key in (
    "version", "registry_sha256", "groups_sha256",
    "max_chars", "chunk_bytes", "batch", "k",
    "deduplication", "pooling", "selection", "exclusion",
):
    assert a[0][key] == b[0][key], f"Processing differs: {key}"

same_first = comparable = 0
overlaps = []
disagreements = []

for left, right in zip(a[3], b[3]):
    x = [i for i, score in left["near"]]
    y = [i for i, score in right["near"]]
    if x and y:
        comparable += 1
        same_first += x[0] == y[0]
        if x[0] != y[0]:
            disagreements.append({
                "query_id": left["id"],
                "granite_neighbour": x[0],
                "minilm_neighbour": y[0],
            })
    if x:
        overlaps.append(len(set(x) & set(y)) / len(x))

report = {
    "runs": dict(RUNS),
    "passages": len(a[1]),
    "same_first_neighbour": same_first,
    "comparable_first_neighbours": comparable,
    "mean_top10_overlap": sum(overlaps) / len(overlaps) if overlaps else None,
    "models": {},
    "disagreements": disagreements,
}

for (model, identifier), run in zip(RUNS, loaded):
    first, top10 = Counter(), Counter()
    for record in run[3]:
        if record["near"]:
            first[record["near"][0][0]] += 1
        top10.update(i for i, score in record["near"])

    statistics = {
        "dimensions": run[2]["dimensions"],
        "seconds_including_cache_reads":
            run[2]["seconds_including_cache_reads"],
        "maximum_first_frequency": max(first.values(), default=0),
        "maximum_top10_frequency": max(top10.values(), default=0),
        "passage_330_first": first[330],
        "passage_330_top10": top10[330],
        "most_frequent_first": first.most_common(5),
    }
    report["models"][model] = statistics
    print("\n" + model)
    print(json.dumps(statistics, indent=2))
    for index, count in first.most_common(5):
        occurrence = run[1][index]["occurrences"][0]
        print(
            f"  {index}: first={count}, top10={top10[index]} | "
            f"{occurrence['sources'][0]} | turn {occurrence['turn']}"
        )

print(f"\nSame first neighbour: {same_first}/{comparable}")
print("Mean top-ten overlap:", report["mean_top10_overlap"])

output = Path("reports") / (
    "neighbour-model-comparison-" + RUNS[0][1] + "-" + RUNS[1][1]
)
output.mkdir(parents=True, exist_ok=True)
target = output / "comparison.json"
target.write_text(
    json.dumps(report, indent=2) + "\n", encoding="utf-8"
)
print("Saved:", target)
