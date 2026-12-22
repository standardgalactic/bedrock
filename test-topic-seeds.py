import json
import math
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

fixture_path = Path("tests/fixtures/constructed-languages-v1.json")
if not fixture_path.exists():
    raise SystemExit("Run seed-constructed-languages.py first.")
fixture = json.loads(fixture_path.read_text(encoding="utf-8"))

description_path = sorted(
    Path("reports").glob("constructed-languages-*/results.json")
)[-1]
description = json.loads(description_path.read_text(encoding="utf-8"))
parent_path = Path(description["parent_run"])
parent = json.loads(parent_path.read_text(encoding="utf-8"))
model = parent["model"]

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
if installed is None or installed["digest"] != parent["model_digest"]:
    raise SystemExit("Model identity differs from the cached run.")

positive = [case for case in fixture["cases"] if case["relevant"]]
seed_texts = [
    case["text"].encode("utf-8")[:384].decode("utf-8", errors="ignore")
    for case in positive
]
answer = api("/api/embed", {
    "model": model,
    "input": seed_texts,
    "truncate": False,
})
vectors = answer["embeddings"]
if len(vectors) != len(positive):
    raise SystemExit("Seed embedding count mismatch.")

normalized = []
for vector in vectors:
    norm = math.sqrt(sum(x*x for x in vector))
    if not norm:
        raise SystemExit("Zero seed vector.")
    normalized.append([x/norm for x in vector])

seed_identities = {
    (case["source_family"], case["turn"], case["part"])
    for case in positive
}
description_scores = {
    row["sample_id"]: row["cosine"]
    for row in description["ranking"]
}

ranking = []
for passage in parent["passages"]:
    identity = (
        passage["source_family"], passage["turn"], passage["part"]
    )
    if identity in seed_identities:
        continue
    if any(len(v) != len(passage["vector"]) for v in normalized):
        raise SystemExit("Embedding dimension mismatch.")

    scores = [
        sum(a*b for a, b in zip(vector, passage["vector"]))
        for vector in normalized
    ]
    best = max(range(len(scores)), key=lambda i: scores[i])
    ranking.append({
        "sample_id": passage["sample_id"],
        "title": passage["title"],
        "sources": passage["sources"],
        "role": passage["role"],
        "turn": passage["turn"],
        "part": passage["part"],
        "description_score": description_scores[passage["sample_id"]],
        "seed_score": scores[best],
        "closest_seed_source": positive[best]["source"],
        "embedded_excerpts": passage["embedded_excerpts"],
    })

seed_ranking = sorted(
    ranking, key=lambda r: (-r["seed_score"], r["sample_id"])
)
description_ranking = sorted(
    ranking, key=lambda r: (-r["description_score"], r["sample_id"])
)

print("CATEGORY DESCRIPTION")
for row in description_ranking[:5]:
    print(
        f"  {row['description_score']:.3f} | "
        f"{row['sample_id']} | {row['title']}"
    )

print("\nREVIEWED EXAMPLE RETRIEVAL")
for row in seed_ranking[:5]:
    print(
        f"\n{row['seed_score']:.3f} | "
        f"{row['sample_id']} | {row['title']}"
    )
    print("Closest example:", row["closest_seed_source"])
    print(f"Role: {row['role']} | turn {row['turn']}")
    for number, excerpt in enumerate(row["embedded_excerpts"], 1):
        print(f"\nExcerpt {number}:\n{excerpt['text']}")

stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
output = Path("reports") / f"constructed-language-seeds-{stamp}"
output.mkdir(parents=True, exist_ok=False)
target = output / "results.json"
target.write_text(
    json.dumps({
        "fixture": str(fixture_path),
        "description_run": str(description_path),
        "passage_run": str(parent_path),
        "model": model,
        "model_digest": parent["model_digest"],
        "method": "maximum_cosine_to_positive_seed",
        "seed_inputs": [
            {
                "source": case["source"],
                "turn": case["turn"],
                "embedded_text": text,
                "vector": vector,
            }
            for case, text, vector in zip(positive, seed_texts, normalized)
        ],
        "seed_ranking": seed_ranking,
        "description_ranking": description_ranking,
        "limitations": (
            "Exact positive seed passages excluded from candidates. "
            "Other passages from the same conversations may remain. "
            "Negative fixture example is not used to adjust rankings. "
            "Scores require relevance review."
        ),
    }, ensure_ascii=False, indent=2) + "\n",
    encoding="utf-8",
)
print("\nSaved:", target)
