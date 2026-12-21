import hashlib
import json
import math
import random
import subprocess
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

MODEL = "granite-embedding:30m"
CATALOG = Path(
    "derived/archive-catalog-20261221T213735345750Z/catalog.jsonl"
)
LIMIT = 64
PER_ROLE = 4
MAX_CHARS = 400
METHOD = "role_balanced_document_pilot_v1"

def rows(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]

def api(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        "http://localhost:11434" + path,
        data=data,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        if not (
            error.code == 400
            and path == "/api/embed"
            and "context length" in detail.lower()
            and body is not None
        ):
            raise RuntimeError(detail) from error

        values = body["input"]
        if isinstance(values, str):
            values = [values]

        if len(values) > 1:
            print(
                f"Context limit: checking {len(values)} inputs individually",
                flush=True
            )
            results = [
                api(path, {**body, "input": [value]})
                for value in values
            ]
            return {
                "embeddings": [r["embeddings"][0] for r in results],
                "input_parts": [
                    r.get("input_parts", [[value]])[0]
                    for value, r in zip(values, results)
                ],
            }

        value = values[0]
        if len(value) < 2:
            raise RuntimeError(
                "Even a single-character input exceeded context: " + detail
            ) from error

        midpoint = len(value)//2
        spaces = [
            i for i in range(
                max(1, midpoint-40), min(len(value), midpoint+41)
            )
            if value[i].isspace()
        ]
        cut = min(spaces, key=lambda i: abs(i-midpoint)) if spaces else midpoint
        pieces = [value[:cut], value[cut:]]
        print(
            f"Splitting oversized excerpt: {len(value)} characters",
            flush=True
        )
        results = [
            api(path, {**body, "input": [piece]})
            for piece in pieces
        ]

        leaves = []
        vectors = []
        for piece, result in zip(pieces, results):
            leaves.extend(result.get("input_parts", [[piece]])[0])
            vectors.extend(
                result.get("_leaf_vectors", [[result["embeddings"][0]]])[0]
            )

        if "".join(leaves) != value:
            raise RuntimeError("Split input did not preserve the original text")
        dimensions = len(vectors[0])
        if any(len(v) != dimensions for v in vectors):
            raise RuntimeError("Split embedding dimensions differ")
        pooled = unit([
            sum(len(part)*vector[i] for part, vector in zip(leaves, vectors))
            for i in range(dimensions)
        ])
        return {
            "embeddings": [pooled],
            "input_parts": [leaves],
            "_leaf_vectors": [vectors],
        }


def unit(vector):
    if not vector or not all(math.isfinite(x) for x in vector):
        raise ValueError("Invalid vector")
    norm = math.sqrt(sum(x*x for x in vector))
    if not norm:
        raise ValueError("Zero vector")
    return [x/norm for x in vector]

def centroid(vectors):
    if not vectors:
        return None
    dimensions = len(vectors[0])
    if any(len(v) != dimensions for v in vectors):
        raise ValueError("Inconsistent vector dimensions")
    return unit([
        sum(v[i] for v in vectors)/len(vectors)
        for i in range(dimensions)
    ])

def save(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8"
    )

catalog = rows(CATALOG)
registry_path = Path(json.loads(
    (CATALOG.parent / "summary.json").read_text()
)["registry"])
registry = {r["source_family"]: r for r in rows(registry_path)}

families = {}
for record in catalog:
    if record["conversation_registry_member"]:
        families.setdefault(record["source_family"], []).append(record)

pool = sorted(families)
mandatory = [
    sha for sha in pool
    if any(
        Path(r["source"]).stem == "Morphogenetic Frameworks"
        for r in families[sha]
    )
]
pool = [sha for sha in pool if sha not in mandatory]
random.Random(20261221).shuffle(pool)
selected = (mandatory + pool)[:LIMIT]

installed = api("/api/tags")
model_info = next(
    (m for m in installed["models"] if m["name"] == MODEL), None
)
if model_info is None:
    raise SystemExit(f"{MODEL} is not installed.")
digest = model_info["digest"]

cache = Path("embeddings/granite30m") / digest
cache.mkdir(parents=True, exist_ok=True)
run = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
out = Path("reports") / f"semantic-pilot-{run}"
out.mkdir(parents=True, exist_ok=False)

documents = []
inputs = {}

for sha in selected:
    metadata = registry[sha]
    path = Path(metadata["turns_file"])
    if hashlib.sha256(path.read_bytes()).hexdigest() != metadata["turns_file_sha256"]:
        raise SystemExit(f"Extraction hash mismatch: {path}")
    turns = rows(path)
    snippets = []

    for role in ("prompt", "response"):
        candidates = []
        for turn in turns:
            if turn["role"] != role:
                continue
            segments = turn.get("body_segments") or [{
                "part": 1, "text": turn["text"]
            }]
            for segment in segments:
                full = " ".join(segment["text"].split())
                if len(full) < 20:
                    continue
                excerpt = full[:MAX_CHARS]
                if len(full) > MAX_CHARS and " " in excerpt:
                    excerpt = excerpt.rsplit(" ", 1)[0]
                candidates.append({
                    "role": role,
                    "turn": turn["turn"],
                    "part": segment["part"],
                    "text": excerpt,
                    "turn_review_flags": turn.get("review_flags", []),
                })

        count = min(PER_ROLE, len(candidates))
        positions = (
            [round(i*(len(candidates)-1)/(count-1)) for i in range(count)]
            if count > 1 else list(range(count))
        )
        for position in positions:
            snippet = candidates[position]
            key = hashlib.sha256(json.dumps({
                "model_digest": digest,
                "method": METHOD,
                "text": snippet["text"],
            }, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            snippet["embedding_key"] = key
            inputs[key] = snippet["text"]
            snippets.append(snippet)

    if not snippets:
        raise SystemExit(f"No eligible excerpts in {path}")

    aliases = sorted(families[sha], key=lambda r: (
        not r["source"].startswith("stack/"), r["source"]
    ))
    documents.append({
        "source_family": sha,
        "title": aliases[0]["working_title"],
        "sources": [r["source"] for r in aliases],
        "snapshot_dates": sorted({
            r["snapshot_date"] for r in aliases if r["snapshot_date"]
        }),
        "turns_file": str(path),
        "selected_pass": metadata["selected_pass"],
        "document_flags": metadata["document_flags"],
        "turn_flag_counts": metadata["turn_flag_counts"],
        "snippets": snippets,
    })

save(out / "selection.json", documents)
save(out / "protocol.json", {
    "overflow_policy": "split_rejected_inputs_and_character_weighted_pool",
    "embedding_cache": str(cache),
    "method": METHOD,
    "model": MODEL,
    "model_digest": digest,
    "catalog": str(CATALOG),
    "registry": str(registry_path),
    "documents": len(documents),
    "excerpts_per_role": PER_ROLE,
    "maximum_excerpt_characters": MAX_CHARS,
    "sampling_seed": 20261221,
    "ollama_version": api("/api/version"),
})

vectors = {}
missing = []
for key in inputs:
    path = cache / f"{key}.json"
    if path.exists():
        record = json.loads(path.read_text())
        if record["model_digest"] != digest or record["text"] != inputs[key]:
            raise SystemExit(f"Cache identity mismatch: {path}")
        vectors[key] = unit(record["embedding"])
    else:
        missing.append(key)

print(
    f"{len(documents)} documents; {len(inputs)} unique excerpts; "
    f"{len(missing)} need embedding",
    flush=True
)
started = time.perf_counter()

for start in range(0, len(missing), 16):
    keys = missing[start:start+16]
    answer = api("/api/embed", {
        "model": MODEL,
        "input": [inputs[key] for key in keys],
        "truncate": False,
        "keep_alive": "5m",
    })
    if len(answer["embeddings"]) != len(keys):
        raise SystemExit("Embedding count mismatch")
    for position, (key, vector) in enumerate(zip(keys, answer["embeddings"])):
        vector = unit(vector)
        save(cache / f"{key}.json", {
            "model_digest": digest,
            "text": inputs[key],
            "embedded_parts": answer.get(
                "input_parts", [[inputs[k]] for k in keys]
            )[position],
            "overflow_policy": "character_weighted_split_pooling",
            "embedding": vector,
        })
        vectors[key] = vector
    print(
        f"Embedded {min(start+16, len(missing))}/{len(missing)} "
        f"({time.perf_counter()-started:.1f}s)",
        flush=True
    )

for document in documents:
    sides = {}
    for role in ("prompt", "response"):
        sides[role] = centroid([
            vectors[s["embedding_key"]]
            for s in document["snippets"] if s["role"] == role
        ])
    document["role_vectors"] = sides
    document["document_vector"] = centroid([
        vector for vector in sides.values() if vector is not None
    ])

for document in documents:
    neighbours = []
    for other in documents:
        if other["source_family"] == document["source_family"]:
            continue
        score = sum(
            a*b for a, b in zip(
                document["document_vector"], other["document_vector"]
            )
        )
        neighbours.append({
            "source_family": other["source_family"],
            "title": other["title"],
            "cosine": score,
        })
    document["neighbours"] = sorted(
        neighbours, key=lambda r: (-r["cosine"], r["source_family"])
    )[:5]

save(out / "documents.json", documents)
for document in documents[:8]:
    print("\n" + document["title"])
    for neighbour in document["neighbours"][:3]:
        print(f'  {neighbour["cosine"]:.3f} | {neighbour["title"]}')

subprocess.run(["ollama", "stop", MODEL], capture_output=True)
print(f"\nSaved: {out}")
