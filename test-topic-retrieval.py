import json
import math
import re
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

MODEL = "granite-embedding:30m"
QUERIES = {
    "cognition_and_consciousness": (
        "Mind, consciousness, perception, cognitive processes, "
        "brain activity, and explanations of subjective experience."
    ),
    "biological_and_robotic_control": (
        "Biomimetic robots, prosthetic limbs, brain computer interfaces, "
        "motor control, sensors, and biological movement."
    ),
    "programming_and_computation": (
        "Programming languages, software tools, computational systems, "
        "digital logic, and computer interfaces."
    ),
    "mathematics_and_formal_logic": (
        "Mathematical definitions, symbolic axioms, set theory, "
        "formal logic, proofs, and incompleteness."
    ),
    "language_and_writing": (
        "Languages, translation, literary interpretation, writing style, "
        "narrative consistency, and revising prose."
    ),
    "entropy_and_complex_systems": (
        "Entropy, thermodynamics, self organization, complex systems, "
        "information spread, and uncertainty."
    ),
}

def api(route, payload=None):
    request = urllib.request.Request(
        "http://localhost:11434" + route,
        data=None if payload is None else json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=180) as response:
        return json.load(response)

def unit(vector):
    size = math.sqrt(sum(x * x for x in vector))
    if not size:
        raise ValueError("Zero-length embedding")
    return [x / size for x in vector]

def excerpts(text):
    # At most 384 UTF-8 bytes per excerpt, leaving room within the
    # model's short context. Record every sampled character span.
    starts = sorted({0, max(0, len(text)//2 - 100), max(0, len(text)-384)})
    output = []
    seen = set()
    for start in starts:
        piece = text[start:].encode("utf-8")[:384].decode(
            "utf-8", errors="ignore"
        )
        if piece.strip() and piece not in seen:
            output.append({
                "start": start,
                "end": start + len(piece),
                "text": piece,
            })
            seen.add(piece)
    return output

def embed(texts):
    answer = api("/api/embed", {
        "model": MODEL,
        "input": texts,
        "truncate": False,
    })
    vectors = answer["embeddings"]
    if len(vectors) != len(texts):
        raise ValueError("Embedding count mismatch")
    return [unit(vector) for vector in vectors]

def words(text):
    return set(re.findall(r"[^\W_]+", text.casefold()))

sample_path = sorted(
    Path("reports").glob("categorization-sample-*/sample.json")
)[-1]
sample = json.loads(sample_path.read_text(encoding="utf-8"))

tags = api("/api/tags")
model_info = next(
    (m for m in tags["models"]
     if m.get("name") in {MODEL, MODEL + ":latest"}
     or m.get("model") == MODEL),
    None,
)
if model_info is None:
    raise SystemExit("Installed model not found: " + MODEL)

stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
output = Path("reports") / f"topic-retrieval-{stamp}"
output.mkdir(parents=True, exist_ok=False)
started = time.monotonic()
passages = []

for number, record in enumerate(sample["records"], 1):
    parts = excerpts(record["text"])
    vectors = embed([part["text"] for part in parts])
    dimension = len(vectors[0])
    if any(len(v) != dimension for v in vectors):
        raise ValueError("Inconsistent vector dimensions")
    pooled = unit([
        sum(v[i] for v in vectors) / len(vectors)
        for i in range(dimension)
    ])
    passages.append({
        **record,
        "embedded_excerpts": parts,
        "vector": pooled,
    })
    print(f"Embedded {number}/{len(sample['records'])}", flush=True)

query_vectors = embed(list(QUERIES.values()))
results = []

for (topic, query), query_vector in zip(QUERIES.items(), query_vectors):
    if any(len(p["vector"]) != len(query_vector) for p in passages):
        raise ValueError("Query and passage dimensions differ")
    query_words = words(query)
    ranked = []
    for passage in passages:
        sampled_text = "\n".join(
            part["text"] for part in passage["embedded_excerpts"]
        )
        ranked.append({
            "sample_id": passage["sample_id"],
            "title": passage["title"],
            "role": passage["role"],
            "sources": passage["sources"],
            "turn": passage["turn"],
            "part": passage["part"],
            "preview": re.sub(r"\s+", " ", passage["text"][:300]),
            "cosine": sum(
                a*b for a, b in zip(query_vector, passage["vector"])
            ),
            "word_overlap": len(query_words & words(sampled_text)),
        })

    semantic = sorted(ranked, key=lambda r: (-r["cosine"], r["sample_id"]))
    lexical = sorted(
        ranked, key=lambda r: (-r["word_overlap"], r["sample_id"])
    )
    results.append({
        "topic": topic,
        "query": query,
        "query_vector": query_vector,
        "semantic_top5": semantic[:5],
        "word_overlap_top5": lexical[:5],
    })

    print("\nTOPIC:", topic)
    for name, candidates in (("EMBEDDING", semantic), ("WORD OVERLAP", lexical)):
        print(" ", name)
        for candidate in candidates[:5]:
            score = (
                f"{candidate['cosine']:.3f}"
                if name == "EMBEDDING"
                else str(candidate["word_overlap"])
            )
            print(
                f"    {score} | {candidate['sample_id']} | "
                f"{candidate['title']}"
            )

report = {
    "model": MODEL,
    "model_digest": model_info["digest"],
    "sample": str(sample_path),
    "method": "equal_weight_mean_of_unit_sampled_excerpt_vectors",
    "elapsed_seconds": round(time.monotonic() - started, 3),
    "limitations": (
        "Stratified 36-passage pilot; sampled excerpts may miss content. "
        "Cosine scores are not probabilities. Word overlap is a simple "
        "unweighted count, with ties ordered by sample ID."
    ),
    "passages": passages,
    "results": results,
}
target = output / "results.json"
target.write_text(
    json.dumps(report, ensure_ascii=False, indent=2) + "\n",
    encoding="utf-8",
)
print("\nSaved:", target)
