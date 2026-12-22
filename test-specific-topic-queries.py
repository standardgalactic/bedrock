import json
import math
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

probes = [
    {
        "id": "robot_fish",
        "query": (
            "A biomimetic robot fish swims backward using central pattern "
            "generators, phase delays, and motor control signals."
        ),
        "target": "C010",
    },
    {
        "id": "lojban",
        "query": "Discussion of Lojban and universal languages.",
        "target": "C005",
    },
    {
        "id": "formal_axioms",
        "query": (
            "Formal ontology spatial axioms expressed with quantifiers, "
            "logical implications, and relations between entities and regions."
        ),
        "target": "C018",
    },
    {
        "id": "prosthetic_control",
        "query": (
            "Controlling prosthetic limbs using brain computer interfaces, "
            "sensors, and feedback."
        ),
        "target": "C017",
    },
]

parent = sorted(
    Path("reports").glob("topic-retrieval-*/results.json")
)[-1]
report = json.loads(parent.read_text(encoding="utf-8"))
model = report["model"]

def api(route, payload=None):
    request = urllib.request.Request(
        "http://localhost:11434" + route,
        data=None if payload is None else json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=180) as response:
        return json.load(response)

installed = next(
    (m for m in api("/api/tags")["models"]
     if m.get("name") == model or m.get("model") == model),
    None,
)
if installed is None or installed["digest"] != report["model_digest"]:
    raise SystemExit("Model identity differs from the cached passage run.")

answer = api("/api/embed", {
    "model": model,
    "input": [p["query"] for p in probes],
    "truncate": False,
})
vectors = answer["embeddings"]
if len(vectors) != len(probes):
    raise SystemExit("Query embedding count mismatch.")

results = []
for probe, vector in zip(probes, vectors):
    norm = math.sqrt(sum(x*x for x in vector))
    if not norm:
        raise SystemExit("Zero query vector.")
    vector = [x/norm for x in vector]
    ranking = []
    for passage in report["passages"]:
        if len(vector) != len(passage["vector"]):
            raise SystemExit("Embedding dimension mismatch.")
        ranking.append({
            "sample_id": passage["sample_id"],
            "title": passage["title"],
            "cosine": sum(
                a*b for a, b in zip(vector, passage["vector"])
            ),
        })
    ranking.sort(key=lambda r: (-r["cosine"], r["sample_id"]))
    target_rank = next(
        i for i, row in enumerate(ranking, 1)
        if row["sample_id"] == probe["target"]
    )
    results.append({
        **probe,
        "query_vector": vector,
        "target_rank": target_rank,
        "ranking": ranking,
    })
    print(f"\n{probe['id']} | target rank: {target_rank}")
    for row in ranking[:5]:
        print(
            f"  {row['cosine']:.3f} | "
            f"{row['sample_id']} | {row['title']}"
        )

stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
output = Path("reports") / f"specific-topic-queries-{stamp}"
output.mkdir(parents=True, exist_ok=False)
target = output / "results.json"
target.write_text(
    json.dumps({
        "parent_run": str(parent),
        "model": model,
        "model_digest": report["model_digest"],
        "note": (
            "Targeted development probes written after inspecting failures. "
            "Passage vectors unchanged; not held-out retrieval accuracy."
        ),
        "results": results,
    }, ensure_ascii=False, indent=2) + "\n",
    encoding="utf-8",
)
print("\nSaved:", target)
