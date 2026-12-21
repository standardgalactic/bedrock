import hashlib
import json
import math
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from passage_quality_v2 import exclusion_reason

PARENT = Path("reports/semantic-pilot-v2-20261221T215000097477Z")
documents = json.loads(
    (PARENT / "documents.json").read_text(encoding="utf-8")
)
previous = json.loads(
    (PARENT / "passage-neighbour-review.json").read_text(encoding="utf-8")
)
probes = previous["results"]

# Preserve reviewed relationships before changing the candidate pool.
relationships = [
    ("material_design", "Galactica Language Model Science", 11,
     "unsupported_association"),
    ("emotion_and_philosophy", "Morphogenetic Frameworks", 51,
     "unsupported_association"),
    ("poetry_and_myth", "Translate Old English Poem", 1,
     "textual_reuse"),
    ("emotion_and_philosophy", "Orwellian Numbers", 18,
     "shared_named_reference"),
]
frozen = []
for probe_id, title, turn, label in relationships:
    result = next(r for r in probes if r["probe_id"] == probe_id)
    hit = next(
        h for h in result["methods"]["raw"]
        if h["title"] == title and h["turn"] == turn
    )
    frozen.append({
        "probe_id": probe_id,
        "probe": result["probe"],
        "target": hit,
        "reviewed_relation": label,
        "basis": "inspection_of_saved_excerpts",
    })

fixtures = Path("tests/fixtures")
fixtures.mkdir(parents=True, exist_ok=True)
fixture = fixtures / "retrieval-relations-v1.json"
payload = {"parent_run": str(PARENT), "cases": frozen}
if fixture.exists():
    if json.loads(fixture.read_text(encoding="utf-8")) != payload:
        raise SystemExit("Frozen fixture differs; nothing overwritten.")
else:
    fixture.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

# Real failure cases and meaningful short prompts we must retain.
checks = [
    ("A summary of the whole conversation.", True),
    ("A complete list of my theses, from the beginning, with no explanation.", True),
    ("citation processed text from a paper.", True),
    ("Please translate: Te ipsum ante aliquid aliud", False),
    ("A scientific theory.", False),
    ("Could you summarize the role of Markov blankets?", False),
]
for text, expected in checks:
    actual = exclusion_reason({"role": "prompt", "text": text}) is not None
    if actual != expected:
        raise SystemExit("Quality regression failed: " + text)
print(f"Quality regression checks passed: {len(checks)}")

def unit(vector):
    length = math.sqrt(sum(x*x for x in vector))
    return [x/length for x in vector] if length > 1e-12 else None

def centroid(vectors):
    if not vectors:
        return None
    dimensions = len(vectors[0])
    if any(len(v) != dimensions for v in vectors):
        raise ValueError("Vector dimensions differ")
    return unit([
        sum(v[i] for v in vectors)/len(vectors)
        for i in range(dimensions)
    ])

def dot(a, b):
    if len(a) != len(b):
        raise ValueError("Vector dimensions differ")
    return sum(x*y for x, y in zip(a, b))

def identity(passage):
    return (
        passage["embedding_key"], passage["role"],
        passage["turn"], passage["part"]
    )

run = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
out = Path("reports") / f"semantic-pilot-v4-{run}"
out.mkdir(parents=True, exist_ok=False)
excluded = []
retained = []
original_lookup = {}
counts = Counter()

for document in documents:
    kept = []
    for passage in document["passage_vectors"]:
        complete = {
            **passage,
            "source_family": document["source_family"],
            "title": document["title"],
            "sources": document["sources"],
        }
        original_lookup[
            (document["source_family"], identity(passage))
        ] = complete
        reason = exclusion_reason(passage)
        if reason:
            counts[reason] += 1
            excluded.append({
                k: v for k, v in {**complete, "reason": reason}.items()
                if k != "vector"
            })
        else:
            kept.append(passage)
            retained.append(complete)

    document["passage_vectors"] = kept
    kept_ids = {identity(p) for p in kept}
    document["snippets"] = [
        s for s in document["snippets"] if identity(s) in kept_ids
    ]
    document["role_vectors"] = {
        role: centroid([p["vector"] for p in kept if p["role"] == role])
        for role in ("prompt", "response")
    }
    document["document_vector"] = centroid([
        v for v in document["role_vectors"].values() if v is not None
    ])

if not retained:
    raise SystemExit("No passages remain.")

mean = [
    sum(p["vector"][i] for p in retained)/len(retained)
    for i in range(len(retained[0]["vector"]))
]
def centred(vector):
    return unit([x-m for x, m in zip(vector, mean)])

for passage in retained:
    passage["_centred"] = centred(passage["vector"])

def word_tokens(text):
    return re.findall(r"\w+", text.casefold())

def relation_hints(probe, target):
    def shingles(text):
        tokens = word_tokens(text)
        return {tuple(tokens[i:i+5]) for i in range(len(tokens)-4)}
    a, b = shingles(probe["text"]), shingles(target["text"])
    containment = len(a & b)/min(len(a), len(b)) if a and b else 0
    shared = []
    for name in ("Ellul", "Cyc", "Orpheus", "Prigogine", "Monica Anderson"):
        pattern = re.compile(r"(?<!\w)" + re.escape(name) + r"(?!\w)", re.I)
        if pattern.search(probe["text"]) and pattern.search(target["text"]):
            shared.append(name)
    return {
        "five_word_shingle_containment": containment,
        "textual_reuse_candidate": min(len(a), len(b)) >= 5 and containment >= 0.6,
        "shared_reference_strings": shared,
        "reviewed_relation": None,
    }

review = []
for old_result in probes:
    probe_metadata = old_result["probe"]
    probe = original_lookup[
        (probe_metadata["source_family"], identity(probe_metadata))
    ]
    query_centred = centred(probe["vector"])
    result = {
        "probe_id": old_result["probe_id"],
        "probe": probe_metadata,
        "methods": {},
    }
    print("\nPROBE:", old_result["probe_id"])

    for method in ("raw", "centred"):
        best = {}
        for target in retained:
            if target["source_family"] == probe["source_family"]:
                continue
            a = probe["vector"] if method == "raw" else query_centred
            b = target["vector"] if method == "raw" else target["_centred"]
            if a is None or b is None:
                continue
            score = dot(a, b)
            hit = {
                k: v for k, v in target.items()
                if k not in {"vector", "_centred"}
            }
            hit.update({
                "score": score,
                "relation_hints": relation_hints(probe, target),
            })
            sha = target["source_family"]
            if sha not in best or score > best[sha]["score"]:
                best[sha] = hit
        hits = sorted(
            best.values(), key=lambda h: (-h["score"], h["source_family"])
        )[:5]
        result["methods"][method] = hits
        print(" ", method.upper())
        for hit in hits[:2]:
            print(
                f'    {hit["score"]:.3f} | {hit["title"]} | '
                f'{hit["role"]}, turn {hit["turn"]}'
            )
            print("      " + " ".join(hit["text"].split())[:160])
    review.append(result)

# Recompute document neighbours from the filtered passage set.
for document in documents:
    vector = document["document_vector"]
    hits = []
    if vector is not None:
        for other in documents:
            if (
                other["source_family"] != document["source_family"]
                and other["document_vector"] is not None
            ):
                hits.append({
                    "source_family": other["source_family"],
                    "title": other["title"],
                    "cosine": dot(vector, other["document_vector"]),
                })
    document["neighbours"] = sorted(
        hits, key=lambda h: (-h["cosine"], h["source_family"])
    )[:5]

def save(name, value):
    (out / name).write_text(
        json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8"
    )

save("documents.json", documents)
save("sampling-exclusions.json", excluded)
save("passage-neighbour-review.json", {"results": review})
save("protocol.json", {
    "method": "offline_passage_quality_filter_v4",
    "parent_run": str(PARENT),
    "parent_documents_sha256": hashlib.sha256(
        (PARENT / "documents.json").read_bytes()
    ).hexdigest(),
    "frozen_fixture": str(fixture),
    "new_inference_calls": 0,
    "retained_passages": len(retained),
    "excluded_passages": len(excluded),
    "exclusion_reasons": dict(counts),
    "passage_mean": mean,
})

print("\nExcluded:", dict(counts))
print("Retained passages:", len(retained))
print(f"Saved: {out}")
