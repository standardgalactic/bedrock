import json
import math
import re
from pathlib import Path

folder = Path("reports/semantic-pilot-v2-20261221T215000097477Z")
documents = json.loads(
    (folder / "documents.json").read_text(encoding="utf-8")
)

def unit(vector):
    norm = math.sqrt(sum(x*x for x in vector))
    return [x/norm for x in vector] if norm > 1e-12 else None

def dot(a, b):
    if len(a) != len(b):
        raise ValueError("Vector dimensions differ")
    return sum(x*y for x, y in zip(a, b))

passages = []
for document in documents:
    for passage in document["passage_vectors"]:
        passages.append({
            **passage,
            "vector": unit(passage["vector"]),
            "source_family": document["source_family"],
            "title": document["title"],
            "sources": document["sources"],
        })

if not passages or any(p["vector"] is None for p in passages):
    raise SystemExit("Missing or zero passage vectors")

dimensions = len(passages[0]["vector"])
if any(len(p["vector"]) != dimensions for p in passages):
    raise SystemExit("Vector dimensions differ")

mean = [
    sum(p["vector"][i] for p in passages)/len(passages)
    for i in range(dimensions)
]
for passage in passages:
    passage["centred"] = unit([
        x-m for x, m in zip(passage["vector"], mean)
    ])

stop = set(
    "a an the and or of to in on for is are was were it this that "
    "with by from as be at its their here your you i we our have has "
    "can could would should".split()
)
def words(text):
    return set(re.findall(r"\w+", text.casefold())) - stop

for passage in passages:
    passage["words"] = words(passage["text"])

# Topic probes selected from actual saved excerpts.
specifications = [
    ("mortal_computation", "Morphogenetic Frameworks",
     r"\bmortal\b|\bautopoies\w*|\bmorphogen\w*|\bmarkov\b"),
    ("symbolic_AI", "Palimpsest Versioning",
     r"\bcyc\b|\bsymbolic\b"),
    ("material_design", "Palimpsest Versioning",
     r"\btomograph\w*|\bultraviolet\b|\bweaving\b|\brecycl\w*|\bcrumpled\b"),
    ("translation", "Latin Translation Requested",
     r"\blatin\b|\bgreek\b|\barabic\b|\btranslat\w*"),
    ("emotion_and_philosophy", "Latin Translation Requested",
     r"\bemotion\w*|\btrigger\w*|\btheseus\b|\bellul\b"),
    ("poetry_and_myth", "Orpheus Mythical Lost Wonder",
     r"\borpheus\b|\bpoem\b|\bpoetry\b|\bmyth\w*"),
]

def public(passage):
    return {
        key: value for key, value in passage.items()
        if key not in {"vector", "centred", "words"}
    }

results = []
for label, title, expression in specifications:
    pattern = re.compile(expression, re.I)
    candidates = [
        p for p in passages
        if p["title"] == title and pattern.search(p["text"])
    ]
    if not candidates:
        print(f"\nNO MATCHING SAMPLED EXCERPT: {label} | {title}")
        continue

    prompts = [p for p in candidates if p["role"] == "prompt"]
    pool = prompts or candidates
    probe = sorted(pool, key=lambda p: (
        -len(pattern.findall(p["text"])),
        p["turn"], p["part"]
    ))[0]

    print(f'\nPROBE: {label} | {title}')
    print(f'  {probe["role"]}, turn {probe["turn"]}, part {probe["part"]}')
    print("  " + " ".join(probe["text"].split())[:240])
    entry = {"probe_id": label, "probe": public(probe), "methods": {}}

    for method in ("word_overlap", "raw", "centred"):
        best_by_document = {}
        for target in passages:
            if target["source_family"] == probe["source_family"]:
                continue

            if method == "word_overlap":
                union = probe["words"] | target["words"]
                score = len(probe["words"] & target["words"])/max(1, len(union))
            else:
                field = "vector" if method == "raw" else "centred"
                if probe[field] is None or target[field] is None:
                    continue
                score = dot(probe[field], target[field])

            hit = {
                **public(target),
                "score": score,
                "exact_text_match": target["text"] == probe["text"],
                "relevance_review": None,
            }
            previous = best_by_document.get(target["source_family"])
            if previous is None or score > previous["score"]:
                best_by_document[target["source_family"]] = hit

        hits = sorted(
            best_by_document.values(),
            key=lambda h: (-h["score"], h["source_family"])
        )[:5]
        entry["methods"][method] = hits
        print(" ", method.upper())
        for hit in hits[:2]:
            print(
                f'    {hit["score"]:.3f} | {hit["title"]} | '
                f'{hit["role"]}, turn {hit["turn"]}, part {hit["part"]}'
            )
            print("      " + " ".join(hit["text"].split())[:180])

    results.append(entry)

target = folder / "passage-neighbour-review.json"
with target.open("x", encoding="utf-8") as stream:
    json.dump({
        "centering_basis": "all sampled passage vectors in this pilot",
        "passage_mean": mean,
        "results": results,
    }, stream, ensure_ascii=False, indent=2)

print(f"\nSampled passages: {len(passages)}")
print(f"Saved: {target}")
