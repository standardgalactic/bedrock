import hashlib
import json
import math
import subprocess
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = "http://localhost:11434"
SOURCE = Path("derived/caret-decoding-candidates-20261221T194518478593Z")
run = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
OUT = Path("reports") / f"retrieval-smoke-{run}"
OUT.mkdir(parents=True, exist_ok=False)

MODELS = [
    "all-minilm:22m",
    "granite-embedding:30m",
    "nomic-embed-text:latest",
    "granite-embedding:278m",
    "embeddinggemma:300m",
    "nomic-embed-text-v2-moe:latest",
]
QUERIES = [
    "Being unable to picture things in your mind even when you try.",
    "Thinking without internal pictures or an inner voice.",
    "Local trivializations and projection maps in a fiber bundle.",
    "Describing language meaning using categories and composition.",
]

def api(path, body=None):
    payload = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        BASE + path, data=payload,
        headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise RuntimeError(
            error.read().decode("utf-8", errors="replace")
        ) from error

def save(name, value):
    (OUT / name).write_text(
        json.dumps(value, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8"
    )

def unit(vector):
    if not vector or not all(math.isfinite(v) for v in vector):
        raise ValueError("Invalid embedding")
    norm = math.sqrt(sum(v*v for v in vector))
    if not norm:
        raise ValueError("Zero embedding")
    return [v / norm for v in vector]

# Fixed, evenly spaced selection; titles are not embedded.
passages = []
for source in sorted(SOURCE.glob("*.turns.jsonl")):
    turns = [json.loads(line) for line in source.read_text().splitlines()]
    candidates = []
    for turn in turns:
        text = " ".join(turn["text"].split())
        if len(text) < 80:
            continue
        excerpt = text[:400]
        if len(text) > 400 and " " in excerpt:
            excerpt = excerpt.rsplit(" ", 1)[0]
        candidates.append({
            "source": turn["source"],
            "turn": turn["turn"],
            "role": turn["role"],
            "text": excerpt,
            "derived_input": str(source),
        })
    n = min(24, len(candidates))
    positions = (
        [round(i*(len(candidates)-1)/(n-1)) for i in range(n)]
        if n > 1 else list(range(n))
    )
    passages.extend(candidates[i] for i in positions)

if not passages:
    raise SystemExit("No passages found.")

save("passages.json", passages)
save("queries.json", QUERIES)
save("installed-models.json", api("/api/tags"))
save("ollama-version.json", api("/api/version"))
print(f"{len(passages)} passages, {len(QUERIES)} queries", flush=True)

def format_input(model, text, query=False):
    if model.startswith("nomic-"):
        prefix = "search_query: " if query else "search_document: "
        return prefix + text
    if model.startswith("embeddinggemma"):
        return (
            "task: search result | query: " + text
            if query else "title: none | text: " + text
        )
    return text

for model in MODELS:
    print(f"\nTesting {model}", flush=True)
    started = time.perf_counter()
    responses = []
    try:
        inputs = [
            format_input(model, p["text"]) for p in passages
        ] + [
            format_input(model, q, query=True) for q in QUERIES
        ]
        vectors = []
        for start in range(0, len(inputs), 8):
            batch = inputs[start:start+8]
            result = api("/api/embed", {
                "model": model,
                "input": batch,
                "truncate": False,
                "keep_alive": "5m",
            })
            responses.append(result)
            embedded = result["embeddings"]
            if len(embedded) != len(batch):
                raise ValueError("Embedding count differs from input count")
            vectors.extend(unit(v) for v in embedded)
            print(
                f"  Embedded {len(vectors)}/{len(inputs)}",
                flush=True
            )

        if len({len(v) for v in vectors}) != 1:
            raise ValueError("Inconsistent embedding dimensions")

        document_vectors = vectors[:len(passages)]
        query_vectors = vectors[len(passages):]
        rankings = []
        for query, vector in zip(QUERIES, query_vectors):
            scores = [
                sum(a*b for a, b in zip(vector, doc))
                for doc in document_vectors
            ]
            best = sorted(
                range(len(scores)), key=scores.__getitem__, reverse=True
            )[:3]
            hits = [
                {"cosine": scores[i], **passages[i]} for i in best
            ]
            rankings.append({"query": query, "hits": hits})
            print(f"\n  QUERY: {query}")
            for hit in hits:
                print(
                    f'    {hit["cosine"]:.3f} | '
                    f'{Path(hit["source"]).stem} | turn {hit["turn"]}'
                )
                print(f'      {hit["text"][:140]}')

        elapsed = time.perf_counter() - started
        report = {
            "model": model,
            "elapsed_seconds_including_loading": elapsed,
            "reported_load_seconds": sum(
                r.get("load_duration", 0) for r in responses
            ) / 1e9,
            "dimensions": len(vectors[0]),
            "rankings": rankings,
        }
        name = model.replace(":", "_")
        save(name + ".results.json", report)
        save(name + ".api-responses.json", responses)
        print(f"\n  Completed in {elapsed:.2f}s", flush=True)

    except Exception as error:
        print(f"  FAILED: {error}", flush=True)
        save(model.replace(":", "_") + ".error.json", {
            "model": model, "error": str(error)
        })
    finally:
        subprocess.run(
            ["ollama", "stop", model], capture_output=True
        )

print(f"\nSaved results: {OUT}")
