import json
import math
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

CATEGORY = "constructed_languages"
DESCRIPTION = (
    "Constructed languages, artificial languages, invented grammars, "
    "and deliberately designed systems of human communication, "
    "including Esperanto and Lojban."
)

parent = sorted(
    Path("reports").glob("topic-expansion-retrieval-*/results.json")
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
    "input": [DESCRIPTION],
    "truncate": False,
})
vector = answer["embeddings"][0]
norm = math.sqrt(sum(x*x for x in vector))
if not norm:
    raise SystemExit("Zero query vector.")
vector = [x/norm for x in vector]

ranking = []
for passage in report["passages"]:
    if len(vector) != len(passage["vector"]):
        raise SystemExit("Embedding dimensions differ.")
    ranking.append({
        "sample_id": passage["sample_id"],
        "title": passage["title"],
        "sources": passage["sources"],
        "role": passage["role"],
        "turn": passage["turn"],
        "part": passage["part"],
        "cosine": sum(
            a*b for a, b in zip(vector, passage["vector"])
        ),
        "embedded_excerpts": passage["embedded_excerpts"],
    })

ranking.sort(key=lambda r: (-r["cosine"], r["sample_id"]))

old = next(
    (r for r in report["results"] if r["topic"] == "lojban"),
    None,
)
if old:
    print("PREVIOUS NARROW QUERY")
    for item in old["semantic_top5"]:
        print(
            f"  {item['cosine']:.3f} | "
            f"{item['sample_id']} | {item['title']}"
        )

print("\nBROWSING CATEGORY:", CATEGORY)
print("Description:", DESCRIPTION)

for rank, item in enumerate(ranking[:5], 1):
    print(
        f"\n{rank}. {item['cosine']:.3f} | "
        f"{item['sample_id']} | {item['title']}"
    )
    print(
        f"Role: {item['role']} | turn {item['turn']} | "
        f"part {item['part']}"
    )
    print("Source:", ", ".join(item["sources"]))
    for number, excerpt in enumerate(item["embedded_excerpts"], 1):
        print(f"\nEmbedded excerpt {number}:\n{excerpt['text']}")

stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
output = Path("reports") / f"constructed-languages-{stamp}"
output.mkdir(parents=True, exist_ok=False)
target = output / "results.json"
target.write_text(
    json.dumps({
        "category": CATEGORY,
        "description": DESCRIPTION,
        "parent_run": str(parent),
        "model": model,
        "model_digest": report["model_digest"],
        "query_vector": vector,
        "ranking": ranking,
        "status": "unreviewed_retrieval_candidates",
    }, ensure_ascii=False, indent=2) + "\n",
    encoding="utf-8",
)
print("\nSaved:", target)
