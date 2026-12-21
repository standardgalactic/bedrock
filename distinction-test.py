import hashlib
import json
import math
import re
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

folders = sorted(Path("reports").glob("retrieval-smoke-*"), reverse=True)
source = next(
    (p for p in folders
     if (p / "passages.json").exists()
     and (p / "granite-embedding_30m.api-responses.json").exists()
     and (p / "nomic-embed-text_latest.api-responses.json").exists()),
    None
)
if source is None:
    raise SystemExit("Could not find the completed retrieval-smoke run.")

passages = json.loads((source / "passages.json").read_text())
aph = "Aphantasia and Visual Imagery.mhtml"
sol = "Soliton Chambers.mhtml"

# Fixed source anchors, selected before running these new queries.
cases = [
    {
        "id": "voluntary_vs_spontaneous",
        "query": "Find the user's objection to defining aphantasia only "
                 "as missing voluntary imagery, when spontaneous imagery "
                 "is also absent.",
        "target": [aph, 3],
    },
    {
        "id": "movement_vs_hearing",
        "query": "Find the first-person description of learning pronunciation "
                 "through silent mouth movements and written spelling "
                 "without hearing an internal voice.",
        "target": [aph, 7],
    },
    {
        "id": "measured_typing_speeds",
        "query": "Find the user's reported typing speeds on QWERTY and "
                 "Dvorak, including correcting mistakes before noticing "
                 "the audible warning.",
        "target": [aph, 19],
    },
    {
        "id": "keyboard_design_statement",
        "query": "Find the user's own description of designing an Arabic "
                 "keyboard using shifted letters and familiar QWERTY "
                 "positions, rather than the assistant's assessment.",
        "target": [aph, 21],
    },
    {
        "id": "self_critique_correction",
        "query": "Find the user's correction that self-criticism still "
                 "occurs, while repetitive dwelling is less automatic.",
        "target": [aph, 37],
    },
    {
        "id": "paper_vs_prior_discussion",
        "query": "Find the user's correction that the cited paper concerned "
                 "brain-related decoherence, while the spin theory came "
                 "from an earlier discussion.",
        "target": [sol, 69],
    },
]

run = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
out = Path("reports") / f"distinction-test-{run}"
out.mkdir(parents=True, exist_ok=False)

def save(name, data):
    (out / name).write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )

def key(passage):
    return [Path(passage["source"]).name, passage["turn"]]

for case in cases:
    matches = [p for p in passages if key(p) == case["target"]]
    if len(matches) != 1 or matches[0]["role"] != "prompt":
        raise SystemExit(f"Missing or ambiguous target: {case['id']}")

save("cases.json", cases)
save("inputs.json", {
    "cached_run": str(source),
    "passages_sha256": hashlib.sha256(
        (source / "passages.json").read_bytes()
    ).hexdigest(),
    "purpose": "Designated-anchor retrieval; not exhaustive relevance scoring",
})
print(f"Using cached passages: {source}", flush=True)

def unit(vector):
    norm = math.sqrt(sum(v*v for v in vector))
    if not norm or not all(math.isfinite(v) for v in vector):
        raise ValueError("Invalid vector")
    return [v/norm for v in vector]

stop = set(
    "a an the and or of to in on for is are was were it this that "
    "with by from as be at its their here your you i we our have has "
    "find user users assistant assistants".split()
)
def words(text):
    return set(re.findall(r"\w+", text.casefold())) - stop

def evaluate(name, score):
    results = []
    for qi, case in enumerate(cases):
        entry = {"id": case["id"], "query": case["query"]}
        for mode in ("unfiltered", "prompts_only"):
            candidates = [
                i for i, p in enumerate(passages)
                if mode == "unfiltered" or p["role"] == "prompt"
            ]
            ranked = sorted(
                candidates, key=lambda i: (-score(qi, i), i)
            )
            rank = next(
                n for n, i in enumerate(ranked, 1)
                if key(passages[i]) == case["target"]
            )
            entry[mode] = {
                "target_rank": rank,
                "top3": [
                    {"score": score(qi, i), **passages[i]}
                    for i in ranked[:3]
                ],
            }
        results.append(entry)
        print(
            f'  {case["id"]}: target rank '
            f'{entry["unfiltered"]["target_rank"]} -> '
            f'{entry["prompts_only"]["target_rank"]}',
            flush=True
        )

    for mode in ("unfiltered", "prompts_only"):
        ranks = [r[mode]["target_rank"] for r in results]
        print(
            f'  {mode}: first={sum(r == 1 for r in ranks)}/6, '
            f'top3={sum(r <= 3 for r in ranks)}/6',
            flush=True
        )
    save(name.replace(":", "_") + ".results.json", results)

query_words = [words(c["query"]) for c in cases]
passage_words = [words(p["text"]) for p in passages]
print("\nWord-overlap baseline", flush=True)
evaluate("word_overlap", lambda q, p:
    len(query_words[q] & passage_words[p]) /
    max(1, len(query_words[q] | passage_words[p]))
)

for model in ("granite-embedding:30m", "nomic-embed-text:latest"):
    print(f"\n{model}", flush=True)
    filename = model.replace(":", "_") + ".api-responses.json"
    cached = json.loads((source / filename).read_text())
    docs = [unit(v) for batch in cached for v in batch["embeddings"]]
    docs = docs[:len(passages)]
    if len(docs) != len(passages):
        raise SystemExit("Cached document-vector count mismatch.")

    inputs = [
        ("search_query: " if model.startswith("nomic-") else "")
        + case["query"]
        for case in cases
    ]
    body = {
        "model": model, "input": inputs,
        "truncate": False, "keep_alive": "0s",
    }
    request = urllib.request.Request(
        "http://localhost:11434/api/embed",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    started = time.perf_counter()
    with urllib.request.urlopen(request, timeout=180) as response:
        answer = json.load(response)
    save(model.replace(":", "_") + ".query-api.json", answer)

    queries = [unit(v) for v in answer["embeddings"]]
    if len(queries) != len(cases):
        raise SystemExit("Query-vector count mismatch.")
    if any(len(q) != len(docs[0]) for q in queries):
        raise SystemExit("Vector dimensions do not match cached documents.")

    evaluate(model, lambda q, p:
        sum(a*b for a, b in zip(queries[q], docs[p]))
    )
    print(f"  Query embedding elapsed: {time.perf_counter()-started:.2f}s")

print(f"\nSaved cases, rankings, and query vectors: {out}")
