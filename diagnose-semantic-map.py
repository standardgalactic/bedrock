import json
import math
from collections import Counter
from pathlib import Path

OLD = Path("reports/semantic-pilot-20261221T214228594327Z")
NEW = Path("reports/semantic-pilot-v2-20261221T215000097477Z")

def load(folder):
    return json.loads((folder / "documents.json").read_text(encoding="utf-8"))

def dot(a, b):
    if len(a) != len(b):
        raise ValueError("Vector dimensions differ")
    return sum(x*y for x, y in zip(a, b))

def unit(vector):
    norm = math.sqrt(dot(vector, vector))
    return [x/norm for x in vector] if norm > 1e-12 else None

def rankings(documents, vectors):
    result = {}
    for i, document in enumerate(documents):
        if vectors[i] is None:
            result[document["source_family"]] = []
            continue
        candidates = [
            {
                "source_family": other["source_family"],
                "title": other["title"],
                "cosine": dot(vectors[i], vectors[j]),
            }
            for j, other in enumerate(documents)
            if i != j and vectors[j] is not None
        ]
        result[document["source_family"]] = sorted(
            candidates, key=lambda r: (-r["cosine"], r["source_family"])
        )[:5]
    return result

def describe(label, documents, vectors):
    similarities = sorted(
        dot(vectors[i], vectors[j])
        for i in range(len(vectors))
        for j in range(i)
        if vectors[i] is not None and vectors[j] is not None
    )
    rank = rankings(documents, vectors)
    hubs = Counter(
        hit["title"] for matches in rank.values() for hit in matches
    )
    print("\n" + label)
    print(
        f"Pairwise cosine: mean={sum(similarities)/len(similarities):.3f}, "
        f"median={similarities[len(similarities)//2]:.3f}, "
        f"range={similarities[0]:.3f} to {similarities[-1]:.3f}"
    )
    print("Most frequent top-five neighbours:")
    for title, count in hubs.most_common(6):
        print(f"  {count}/{len(documents)-1} lists | {title}")
    return rank

old = load(OLD)
new = load(NEW)
if {d["source_family"] for d in old} != {d["source_family"] for d in new}:
    raise SystemExit("The document selections differ.")

old_rank = describe(
    "Original sampling", old, [d["document_vector"] for d in old]
)
vectors = [d["document_vector"] for d in new]
new_rank = describe("Revised sampling", new, vectors)

dimensions = len(vectors[0])
mean = [
    sum(v[i] for v in vectors)/len(vectors)
    for i in range(dimensions)
]
centred = [
    unit([x-m for x, m in zip(vector, mean)])
    for vector in vectors
]
centred_rank = describe("Revised sampling, mean-centred", new, centred)

overlap = [
    len(
        {r["source_family"] for r in old_rank[sha]}
        & {r["source_family"] for r in new_rank[sha]}
    )
    for sha in old_rank
]
print(f"\nOriginal/revised mean top-five overlap: {sum(overlap)/len(overlap):.2f}/5")

wanted = {
    "Morphogenetic Frameworks", "Latin Translation Requested",
    "Palimpsest Versioning", "Translate Old English Poem",
}
for document in new:
    if document["title"] not in wanted:
        continue
    sha = document["source_family"]
    print("\n" + document["title"])
    for label, rank in (("RAW", new_rank), ("CENTRED", centred_rank)):
        print(" ", label)
        for hit in rank[sha][:3]:
            print(f'    {hit["cosine"]:.3f} | {hit["title"]}')

target = NEW / "geometry-diagnostic.json"
with target.open("x", encoding="utf-8") as stream:
    json.dump({
        "mean_vector": mean,
        "centred_neighbours": centred_rank,
        "original_revised_mean_top5_overlap": sum(overlap)/len(overlap),
    }, stream, ensure_ascii=False, indent=2)
print(f"\nSaved: {target}")
