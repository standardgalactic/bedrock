import ast
import hashlib
import json
import math
import subprocess
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = Path("reports/semantic-pilot-v3-20261221T220132298778Z")
MODEL = "granite-embedding:30m"

def load(path):
    return json.loads(path.read_text(encoding="utf-8"))

def rows(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]

# Reuse the working API's context-limit handling without running its indexer.
module = ast.parse(Path("build-semantic-pilot.py").read_text())
definitions = [
    node for node in module.body
    if isinstance(node, ast.FunctionDef) and node.name in {"api", "unit"}
]
namespace = dict(globals())
exec(compile(
    ast.Module(body=definitions, type_ignores=[]), "embedding_helpers", "exec"
), namespace)
api, unit = namespace["api"], namespace["unit"]

protocol = load(BASE / "protocol.json")
parent = Path(protocol["parent_run"])
parent_protocol = load(parent / "protocol.json")
digest = parent_protocol["model_digest"]
installed = next(
    m for m in api("/api/tags")["models"] if m["name"] == MODEL
)
if installed["digest"] != digest:
    raise SystemExit("Installed model differs from the indexed model.")

documents = load(BASE / "documents.json")
original_documents = load(parent / "documents.json")
document_map = {d["source_family"]: d for d in original_documents}
registry = {
    r["source_family"]: r
    for r in rows(Path(parent_protocol["registry"]))
}
probes = load(BASE / "passage-neighbour-review.json")["results"]
mean = protocol["passage_mean"]

def identity(p):
    return (
        p["source_family"], p["embedding_key"],
        p["role"], p["turn"], p["part"]
    )

original_vectors = {}
for document in original_documents:
    for passage in document["passage_vectors"]:
        record = {**passage, "source_family": document["source_family"]}
        original_vectors[identity(record)] = passage["vector"]

candidates = []
for document in documents:
    for passage in document["passage_vectors"]:
        candidates.append({
            **passage,
            "source_family": document["source_family"],
            "title": document["title"],
            "sources": document["sources"],
        })

def dot(a, b):
    if len(a) != len(b):
        raise ValueError("Vector dimensions differ")
    return sum(x*y for x, y in zip(a, b))

def centred(vector):
    difference = [x-m for x, m in zip(vector, mean)]
    if not any(difference):
        return None
    return unit(difference)

for candidate in candidates:
    candidate["_centred"] = centred(candidate["vector"])

turn_cache = {}
def context_for(probe):
    sha = probe["source_family"]
    if sha not in turn_cache:
        path = Path(document_map[sha]["turns_file"])
        if hashlib.sha256(path.read_bytes()).hexdigest() != registry[sha]["turns_file_sha256"]:
            raise ValueError("Source extraction changed")
        turn_cache[sha] = rows(path)

    turns = turn_cache[sha]
    position = next(i for i, t in enumerate(turns) if t["turn"] == probe["turn"])
    turn = turns[position]
    segments = turn.get("body_segments") or [{"part": 1, "text": turn["text"]}]
    segment = next(s for s in segments if s["part"] == probe["part"])
    text = " ".join(segment["text"].split())
    span = probe.get("normalized_segment_span")

    if span is None:
        start = text.find(probe["text"])
        if start < 0 or text.find(probe["text"], start+1) >= 0:
            raise ValueError("Ambiguous probe location")
        span = [start, start+len(probe["text"])]
    if text[span[0]:span[1]] != probe["text"]:
        raise ValueError("Probe does not match source")

    start, end = max(0, span[0]-160), min(len(text), span[1]+160)
    contextual = text[start:end]
    evidence = [{
        "turn": turn["turn"], "role": turn["role"],
        "part": probe["part"], "normalized_span": [start, end],
        "text": contextual,
    }]

    # Keep multi-part messages separate when their relationship is unresolved.
    if len(text) < 160 and len(segments) == 1:
        parts = []
        if position > 0:
            previous = turns[position-1]
            excerpt = " ".join(previous["text"].split())[-160:]
            parts.append(f'[Previous turn: {previous["role"]}]\n{excerpt}')
            evidence.insert(0, {
                "turn": previous["turn"], "role": previous["role"],
                "text": excerpt, "selection": "last_160_normalized_characters",
            })
        parts.append(f'[Anchor turn: {turn["role"]}]\n{contextual}')
        if position+1 < len(turns):
            following = turns[position+1]
            excerpt = " ".join(following["text"].split())[:160]
            parts.append(f'[Next turn: {following["role"]}]\n{excerpt}')
            evidence.append({
                "turn": following["turn"], "role": following["role"],
                "text": excerpt, "selection": "first_160_normalized_characters",
            })
        contextual = "\n\n".join(parts)

    return contextual, evidence

def ranking(probe, vector, method):
    query = vector if method == "raw" else centred(vector)
    if query is None:
        return []
    best = {}
    for target in candidates:
        if target["source_family"] == probe["source_family"]:
            continue
        target_vector = target["vector"] if method == "raw" else target["_centred"]
        if target_vector is None:
            continue
        score = dot(query, target_vector)
        sha = target["source_family"]
        if sha not in best or score > best[sha]["score"]:
            best[sha] = {
                **{k: v for k, v in target.items()
                   if k not in {"vector", "_centred"}},
                "score": score,
            }
    return sorted(
        best.values(), key=lambda h: (-h["score"], h["source_family"])
    )[:5]

cache = Path("embeddings/query-context") / digest
cache.mkdir(parents=True, exist_ok=True)
stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
out = Path("reports") / f"query-context-{stamp}"
out.mkdir(parents=True, exist_ok=False)
results = []
calls = 0

for result in probes:
    probe = result["probe"]
    text, evidence = context_for(probe)
    key = hashlib.sha256(json.dumps({
        "model_digest": digest,
        "recipe": "adjacent_archival_context_v1",
        "text": text,
    }, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    path = cache / f"{key}.json"

    if path.exists():
        cached = load(path)
        if cached["text"] != text or cached["model_digest"] != digest:
            raise ValueError("Context cache mismatch")
    else:
        answer = api("/api/embed", {
            "model": MODEL, "input": [text],
            "truncate": False, "keep_alive": "5m",
        })
        calls += 1
        cached = {
            "text": text,
            "model_digest": digest,
            "vector": unit(answer["embeddings"][0]),
            "embedded_parts": answer.get("input_parts", [[text]])[0],
        }
        path.write_text(
            json.dumps(cached, ensure_ascii=False), encoding="utf-8"
        )

    entry = {
        "probe_id": result["probe_id"],
        "probe": probe,
        "context_evidence": evidence,
        "context_text": text,
        "embedded_parts": cached["embedded_parts"],
        "conditions": {},
    }
    print("\nPROBE:", result["probe_id"])
    for condition, vector in [
        ("excerpt", original_vectors[identity(probe)]),
        ("context", cached["vector"]),
    ]:
        entry["conditions"][condition] = {}
        for method in ("raw", "centred"):
            hits = ranking(probe, vector, method)
            entry["conditions"][condition][method] = hits
            print(" ", condition.upper(), method.upper())
            for hit in hits[:2]:
                print(
                    f'    {hit["score"]:.3f} | {hit["title"]} | '
                    f'{hit["role"]}, turn {hit["turn"]}'
                )
                if condition == "context":
                    print("      " + " ".join(hit["text"].split())[:160])
    results.append(entry)

(out / "results.json").write_text(json.dumps({
    "method": "adjacent_archival_query_context_v1",
    "candidate_run": str(BASE),
    "candidate_passages": len(candidates),
    "model_digest": digest,
    "centering": "fixed_v3_passage_mean_for_both_conditions",
    "uncached_embedding_requests": calls,
    "results": results,
}, ensure_ascii=False, indent=2), encoding="utf-8")

subprocess.run(["ollama", "stop", MODEL], capture_output=True)
print(f"\nSaved: {out}")
