import importlib.util
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

folder = Path("docs/results/neighbours/8f5a6a712df011c13603015d")
model = "granite-embedding:30m"

def rows(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]

manifest = json.loads((folder / "manifest.json").read_text())
inventory = rows(folder / "passages.jsonl")
summary = json.loads((folder / "summary.json").read_text())
metadata = summary["models"][model]
raw_results = rows(folder / metadata["file"])

cache = Path("derived/embeddings") / folder.name
assert json.loads((cache / "manifest.json").read_text()) == manifest
model_cache = cache / Path(metadata["file"]).stem
parts = sorted(model_cache.glob("[0-9]*.npy"))
if not parts:
    raise SystemExit("Cached embedding batches not found.")

matrix = np.concatenate([
    np.load(path, allow_pickle=False) for path in parts
])
if len(matrix) != len(inventory):
    raise SystemExit("Cached vector count differs from inventory.")

spec = importlib.util.spec_from_file_location(
    "bedrock_neighbours", "embed-prompt-neighbours.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

matrix = module.normalize(matrix)
mean = matrix.mean(axis=0)
centered = module.normalize(matrix - mean)
results = module.neighbours(centered, inventory, manifest["k"], 256)

def statistics(records):
    first, top10 = Counter(), Counter()
    for record in records:
        near = record["near"]
        if near:
            first[near[0][0]] += 1
        top10.update(index for index, score in near)
    return {
        "passage_330_first": first[330],
        "passage_330_top10": top10[330],
        "maximum_first_frequency": max(first.values(), default=0),
        "maximum_top10_frequency": max(top10.values(), default=0),
        "most_frequent_first": first.most_common(10),
    }

new_records = [
    {"id": index, "near": near} for index, near in enumerate(results)
]
overlaps = []
for old, new in zip(raw_results, new_records):
    a = {index for index, score in old["near"]}
    b = {index for index, score in new["near"]}
    if a:
        overlaps.append(len(a & b) / len(a))

report = {
    "parent_run": str(folder),
    "method": "subtract_sample_mean_then_unit_normalize",
    "mean_vector": mean.tolist(),
    "raw": statistics(raw_results),
    "centered": statistics(new_records),
    "mean_top10_overlap": float(np.mean(overlaps)) if overlaps else None,
    "limitation": (
        "Mean fitted to these 500 passages. Reduced neighbour concentration "
        "does not establish improved semantic relevance."
    ),
}

stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
output = Path("reports") / f"neighbour-centering-{stamp}"
output.mkdir(parents=True, exist_ok=False)
with (output / "neighbours.jsonl").open("w", encoding="utf-8") as stream:
    for record in new_records:
        stream.write(json.dumps(record) + "\n")
(output / "summary.json").write_text(
    json.dumps(report, indent=2) + "\n", encoding="utf-8"
)

print(json.dumps({
    key: value for key, value in report.items() if key != "mean_vector"
}, indent=2))
print("Saved:", output)
