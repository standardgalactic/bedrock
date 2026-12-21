import json
from pathlib import Path

folder = Path("reports/semantic-pilot-20261221T214228594327Z")
documents = json.loads(
    (folder / "documents.json").read_text(encoding="utf-8")
)

def vector(document, mode):
    if mode == "combined":
        return document["document_vector"]
    return document["role_vectors"].get(mode)

def neighbours(document, mode):
    query = vector(document, mode)
    if query is None:
        return []
    candidates = []
    for other in documents:
        if other["source_family"] == document["source_family"]:
            continue
        candidate = vector(other, mode)
        if candidate is None:
            continue
        if len(query) != len(candidate):
            raise SystemExit("Vector dimensions differ.")
        candidates.append({
            "source_family": other["source_family"],
            "title": other["title"],
            "cosine": sum(a*b for a, b in zip(query, candidate)),
        })
    return sorted(
        candidates,
        key=lambda r: (-r["cosine"], r["source_family"])
    )[:5]

results = []
for document in documents:
    result = {
        "source_family": document["source_family"],
        "title": document["title"],
        "sources": document["sources"],
        "neighbours": {
            mode: neighbours(document, mode)
            for mode in ("prompt", "response", "combined")
        },
    }
    prompt_ids = {
        n["source_family"] for n in result["neighbours"]["prompt"]
    }
    response_ids = {
        n["source_family"] for n in result["neighbours"]["response"]
    }
    result["shared_prompt_response_top5"] = (
        len(prompt_ids & response_ids)
        if prompt_ids and response_ids else None
    )
    results.append(result)

target = folder / "role-neighbour-comparison.json"
with target.open("x", encoding="utf-8") as stream:
    json.dump(results, stream, ensure_ascii=False, indent=2)

wanted = {
    "Morphogenetic Frameworks",
    "Latin Translation Requested",
    "Palimpsest Versioning",
    "Image Resizing with Entropy",
    "Translate Old English Poem",
    "Orpheus Mythical Lost Wonder",
}
for result in results:
    if result["title"] not in wanted:
        continue
    print("\n" + result["title"])
    for mode, matches in result["neighbours"].items():
        print(" ", mode.upper())
        if not matches:
            print("    No vector available")
        for match in matches[:3]:
            print(f'    {match["cosine"]:.3f} | {match["title"]}')
    print(
        "  Shared prompt/response top-five neighbours:",
        result["shared_prompt_response_top5"]
    )

comparable = [
    r["shared_prompt_response_top5"] for r in results
    if r["shared_prompt_response_top5"] is not None
]
if comparable:
    print(
        f"\nMean shared top-five neighbours: "
        f"{sum(comparable)/len(comparable):.2f}/5 "
        f"across {len(comparable)} documents"
    )
print(f"Saved: {target}")
