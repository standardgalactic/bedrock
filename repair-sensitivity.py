import json
import math
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = Path("reports/retrieval-smoke-20261221T195041241764Z")
TEST = Path("reports/distinction-test-20261221T195651068712Z")
passages = json.loads((BASE / "passages.json").read_text())
cases = json.loads((TEST / "cases.json").read_text())

run = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
out = Path("reports") / f"repair-sensitivity-{run}"
out.mkdir(parents=True, exist_ok=False)

def save(name, value):
    (out / name).write_text(
        json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8"
    )

def corrupt(text):
    result = []
    for char in text:
        if ord(char) < 128:
            result.append(char)
            continue
        for byte in char.encode("utf-8"):
            result.append(
                "^" + chr(byte - 64)
                if 0x80 <= byte <= 0x9F else chr(byte)
            )
    return "".join(result)

def unit(vector):
    if not vector or not all(math.isfinite(v) for v in vector):
        raise ValueError("Invalid vector")
    length = math.sqrt(sum(v*v for v in vector))
    if not length:
        raise ValueError("Zero vector")
    return [v/length for v in vector]

def similarity(a, b):
    if len(a) != len(b):
        raise ValueError("Vector dimensions differ")
    return sum(x*y for x, y in zip(a, b))

def key(passage):
    return [Path(passage["source"]).name, passage["turn"]]

altered = [corrupt(p["text"]) for p in passages]
changed = [
    i for i, p in enumerate(passages) if altered[i] != p["text"]
]
save("passage-pairs.json", [
    {
        "index": i,
        "source": passages[i]["source"],
        "turn": passages[i]["turn"],
        "clean": passages[i]["text"],
        "damaged": altered[i],
    }
    for i in changed
])
save("cases.json", cases)
save("protocol.json", {
    "method": "synthetic_utf8_latin1_caret_replay_v1",
    "clean_vectors_from": str(BASE),
    "query_vectors_from": str(TEST),
    "changed_passages": len(changed),
    "unchanged_passages": len(passages)-len(changed),
})
print(
    f"{len(changed)} altered passages; "
    f"{len(passages)-len(changed)} unchanged controls",
    flush=True
)

for model in ("granite-embedding:30m", "nomic-embed-text:latest"):
    name = model.replace(":", "_")
    batches = json.loads(
        (BASE / (name + ".api-responses.json")).read_text()
    )
    clean = [
        unit(v) for batch in batches for v in batch["embeddings"]
    ][:len(passages)]
    query_response = json.loads(
        (TEST / (name + ".query-api.json")).read_text()
    )
    queries = [unit(v) for v in query_response["embeddings"]]
    if len(clean) != len(passages) or len(queries) != len(cases):
        raise ValueError("Cached input/vector count mismatch")

    damaged = list(clean)
    api_results = []
    print(f"\n{model}", flush=True)

    for start in range(0, len(changed), 8):
        indices = changed[start:start+8]
        inputs = [
            ("search_document: " if model.startswith("nomic-") else "")
            + altered[i]
            for i in indices
        ]
        body = {
            "model": model, "input": inputs,
            "truncate": False, "keep_alive": "5m",
        }
        request = urllib.request.Request(
            "http://localhost:11434/api/embed",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=180) as response:
            result = json.load(response)
        api_results.append(result)
        if len(result["embeddings"]) != len(indices):
            raise ValueError("Embedding count mismatch")
        for i, vector in zip(indices, result["embeddings"]):
            damaged[i] = unit(vector)
        print(
            f"  Embedded {min(start+8, len(changed))}/{len(changed)}",
            flush=True
        )

    # Can each damaged passage find its own clean counterpart?
    identity = []
    for i in changed:
        ranking = sorted(
            range(len(clean)),
            key=lambda j: (-similarity(damaged[i], clean[j]), j)
        )
        identity.append({
            "index": i,
            "source": passages[i]["source"],
            "turn": passages[i]["turn"],
            "counterpart_rank": ranking.index(i)+1,
            "clean_damaged_cosine": similarity(clean[i], damaged[i]),
        })
    recovered = sum(r["counterpart_rank"] == 1 for r in identity)
    print(f"  Clean-counterpart recovery: {recovered}/{len(changed)}")

    results = []
    for case, query in zip(cases, queries):
        entry = {"id": case["id"]}
        for label, vectors in (("clean", clean), ("damaged", damaged)):
            ranking = sorted(
                range(len(passages)),
                key=lambda j: (-similarity(query, vectors[j]), j)
            )
            entry[label + "_rank"] = next(
                rank for rank, j in enumerate(ranking, 1)
                if key(passages[j]) == case["target"]
            )
        results.append(entry)
        print(
            f'  {case["id"]}: clean {entry["clean_rank"]} '
            f'-> damaged {entry["damaged_rank"]}'
        )

    save(name + ".results.json", {
        "counterpart_matching": identity,
        "query_retrieval": results,
    })
    save(name + ".api-responses.json", api_results)

    # Release this model before moving to the next.
    import subprocess
    subprocess.run(["ollama", "stop", model], capture_output=True)

print(f"\nSaved: {out}")
